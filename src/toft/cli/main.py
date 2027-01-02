"""`toft [--tenant T] [--environment E] [--json] <module> <operation> [--field value ...]`.

Commands are generated from every registered operation's params. Each command runs through
one short session that records nothing of itself (no token) and is always closed, also on
Ctrl-C and SIGTERM; the tenant commands run on a Dispatcher with no tenant."""

from __future__ import annotations

import argparse
import dataclasses
import difflib
import functools
import io
import re
import signal
import sys
import threading
import traceback
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any, NoReturn

import toft
from toft import modules
from toft.api import command_groups
from toft.cli.bash_line import read_line
from toft.cli.commands import BESIDE, SHORT, TOP_COMMANDS, Beside, meant, short_for, top_command
from toft.cli.complete import LazyRunner, NameFinder, complete
from toft.cli.deleting import confirm_help, held_back
from toft.cli.escaped import ESCAPED, unescaped
from toft.cli.flags import (
    CONFIRM,
    GLOBALS,
    HELP,
    JSON,
    PASS_ON,
    TOP_FLAGS,
    VERSION,
    add_globals,
    by_flags,
    flag,
    globals_of,
    is_bool,
    operation_flags,
)
from toft.cli.on_level import OnLevel
from toft.cli.prompts import (
    ask_again,
    ask_for_more,
    ask_missing,
    asked_after,
    interactive,
    read_stdin,
)
from toft.cli.render import (
    EXIT_INTERRUPTED,
    EXIT_OTHER,
    EXIT_TERMINATED,
    ToLevel,
    as_cli,
    exit_code,
    issues,
    render,
    say,
)
from toft.cli.runners import Runner, runner_for
from toft.cli.scripts import unix_lines
from toft.console.run_script import refuse_script_in_checkout
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.kept import given_again
from toft.core.params import FieldInfo, describe, list_type, pairs_type, parse, parse_part
from toft.core.tenant import toft_home, worked_in
from toft.core.terminal import letters_of_pipe
from toft.dispatch import (
    ModuleSpec,
    OperationInfo,
    Returns,
    cancelled_run,
    ended_run,
    failed_result,
    may_delete,
    moved_hint,
    value_required_error,
)
from toft.dispatch.fetch import LAKE_TABLE
from toft.dispatch.files import split_dir_name
from toft.session import Session, operations

OWN = "own_"  # ... of a command's own field, given after the operation whose params it takes
SEEN_AT = "saved_at"  # the field that says which save of a preset was read (`runs.kept`)
BY_NAME = "named_"  # ... of a word of a kept call, given by its flag
CONFIRMED = "confirmed"  # argparse dest of --confirm, the command line's own, no param
PREFIX = "p_"  # argparse dest of a field, so fields never clash with the global flags
MOST_CHOICES = 40  # an error lists at most so many: with more, only the help does
REST = "rest_of_operation"  # argparse dest of the words after a `params_of` field's operation


class ArgError(Exception):
    def __init__(self, message: str, hint: str) -> None:
        super().__init__(message)
        self.message, self.hint = message, hint


class Terminated(BaseException):
    """SIGTERM, raised on the main thread so the command's session closes as on Ctrl-C."""


class _Formatter(argparse.HelpFormatter):
    """Shows a required positional bare in usage (`TEXT`, `NAME [NAME ...]`): it parses as
    optional (`nargs="?"`, `"*"`) only so that a terminal can ask for it when it is left out."""

    def _format_args(self, action: argparse.Action, default_metavar: str) -> str:
        if not getattr(action, "toft_required", False):
            return super()._format_args(action, default_metavar)
        name = str(action.metavar or default_metavar)
        return name if action.nargs == argparse.OPTIONAL else f"{name} [{name} ...]"


class Parser(argparse.ArgumentParser):
    """argparse's parser, which never takes an abbreviated flag (`--colo` is no `--color`:
    a typo must not run a command) and says how to fix an error instead of printing usage.
    `own` is the command whose help the hint names (default: this parser's own). `fill` adds
    its arguments when it first parses: an operation's params are read (a kit's from its
    script) only for the command typed."""

    def __init__(
        self,
        *args: Any,
        own: str | None = None,
        fill: Callable[[Parser], None] | None = None,
        **kwargs: Any,
    ) -> None:
        kwargs.setdefault("allow_abbrev", False)
        kwargs.setdefault("formatter_class", _Formatter)
        super().__init__(*args, **kwargs)
        self.own = own
        self._unfilled = fill

    def parse_known_args(self, args: Any = None, namespace: Any = None) -> Any:
        fill, self._unfilled = self._unfilled, None
        if fill is not None:
            fill(self)
        return super().parse_known_args(args, namespace)

    def error(self, message: str) -> NoReturn:
        hint = f"Run: {self.own or self.prog} --help"
        m = re.search(r"invalid choice: '([^']*)' \(choose from (.*)\)", message)
        if m and not message.startswith("argument -"):  # a sub-command: its name is no value
            choices = re.findall(r"[\w.-]+", m[2])
            near = difflib.get_close_matches(m[1], choices, n=1)
            if near:
                hint = f"Did you mean `{near[0]}`? {hint}"
            moved = moved_hint(f"{self.prog.rpartition(' ')[2]}.{m[1].replace('-', '_')}")
            hint = moved or hint  # its old name: where it went, not a close one
            if len(choices) > MOST_CHOICES:  # the toolkit has one for each kit
                message = f"{message[: m.start()]}invalid choice: '{m[1]}' (of {len(choices)})"
        raise ArgError(_without_values(message), hint)


def _without_values(message: str) -> str:
    """argparse's message without what was typed as a flag's value (a password may be
    there): the text after `=`, and an option's invalid choice. A sub-command's choice stays."""
    ignored = re.match(r"argument (-[^:]*): ignored explicit argument ", message, re.DOTALL)
    if ignored:  # `--dry-run/--no-dry-run` -> the long flag, `--dry-run`
        names = ignored[1].split("/")
        return f"`{next((n for n in names if n.startswith('--')), names[0])}` takes no value"
    return re.sub(r"^(argument -[^:]*: invalid choice):? '[^']*'", r"\1", message)


def _invalid_args(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_ARGS", message, hint)


def _unknown_args(
    args: argparse.Namespace, extra: list[str], ops: Sequence[OperationInfo]
) -> NoReturn:
    """Words the parser did not take: the closest flag the command takes (`--dry_run` ->
    `--dry-run`), never a word typed (it may be a value)."""
    info: OperationInfo | None = getattr(args, "info", None)
    where = " ".join(x for x in ("toft", args.command, getattr(args, "op", None)) if x)
    group = command_groups(ops).get(args.command) if args.command else None
    if info is not None:
        valid = operation_flags(info, describe(info.params_cls), own=True)
    elif group is not None:
        valid = [*(g.spelled for g in globals_of(group.values())), HELP]
    elif (command := top_command(args.command)) is not None:
        valid = list(command.flags)
    else:
        valid = list(TOP_FLAGS)
    raise ArgError(*_unrecognized(extra, info, where, valid))


def _unrecognized(
    extra: list[str], info: OperationInfo | None, where: str, valid: Sequence[str]
) -> tuple[str, str]:
    """The message and hint for words the parser did not take. Any of them may be a value (a
    password), so only the first unknown `--flag` is named (before its `=`), with the close
    flag of `valid`; a word after it, a bare word and a `-x` word are counted, never shown."""
    first = next((x for x in extra if x.startswith("-")), "")
    shown = first.split("=", 1)[0] if first.startswith("--") else ""
    hidden = len(extra) - (1 if shown else 0)
    words = f"{hidden} word{'s' if hidden != 1 else ''}"
    if shown:
        message = f"unknown flag `{shown}`" + (f" (and {words} not shown)" if hidden else "")
    else:
        may = "they may be values" if hidden != 1 else "it may be a value"
        message = f"{words} it does not take (not shown: {may})"
    if shown == VERSION and where != "toft":
        return message, f"`{VERSION}` goes right after toft: toft {VERSION}"
    if shown == ESCAPED:
        return _late_escaped()
    if word := _as_a_word(info, shown):
        return message, f"{word} is given without a flag. Run: {where} --help"
    near = []
    # a flag a field replaced (its `was`): no close spelling of a valid flag leads there
    renamed = None
    if info is not None and shown:
        was = (dict(f.was).get(shown) for f in describe(info.params_cls))
        renamed = next((now for now in was if now is not None), None)
    if renamed is not None:
        near = [renamed]
    elif shown:
        near = difflib.get_close_matches(shown.replace("_", "-"), valid, n=1)
    hint = f"Run: {where} --help"
    if info is not None and passed_on(info) is not None and not near:
        return message, _pass_on_hint(info, where)
    if not shown and all(not x.startswith("-") for x in extra):
        if _takes_words(info):
            hint = f"Positional words go together, before the flags. {hint}"
        elif text := _one_text(info):  # cmd.exe takes no single quotes
            together = f'Words that belong together go in double quotes: {where} "{text}"'
            hint = f"{together}. {hint}"
    return message, (f"Did you mean `{near[0]}`? " if near else "") + hint


def _late_escaped() -> tuple[str, str]:
    """`--escaped` after another word: the words before it were read as they are."""
    return (
        f"`{ESCAPED}` is not the first word",
        f"It goes first: toft {ESCAPED} ... It says how every word after it is written.",
    )


def passed_on(info: OperationInfo | None) -> FieldInfo | None:
    """The operation's `rest` field: the words it passes on to a tool, if it has one."""
    if info is None or info.late:  # a late operation (a kit's) never passes words on
        return None
    return next((f for f in describe(info.params_cls) if f.rest), None)


def split_passed(argv: Sequence[str]) -> tuple[list[str], list[str] | None]:
    """`argv` split at its first `--`: toft's words, and the words after it (None without
    one). toft reads only the first part, so a word after `--` is never a flag of toft's,
    whatever argparse's version does with `--`."""
    argv = list(argv)
    if PASS_ON not in argv:
        return argv, None
    at = argv.index(PASS_ON)
    return argv[:at], argv[at + 1 :]


def _pass_on_hint(info: OperationInfo, where: str) -> str:
    """How to pass words on to the tool: `toft storage test SCOPE -- WORDS...`."""
    fields = describe(info.params_cls)
    before = " ".join(flag(f) for f in fields if f.positional and not f.rest)
    return (
        f"Put the words to pass on after `{PASS_ON}`, options too; toft's own flags go before "
        f"it: {where} {before} {PASS_ON} WORDS..."
    )


def _takes_words(info: OperationInfo | None) -> bool:
    """Whether the operation has a positional field that takes several words."""
    fields = describe(info.params_cls) if info is not None else ()
    return any(f.positional and list_type(f.type) is not None for f in fields)


def _as_a_word(info: OperationInfo | None, given: str) -> str | None:
    """The positional word that somebody `given` its name as a flag means: `SQL` for `--sql`."""
    fields = [f for f in describe(info.params_cls) if f.positional] if info is not None else []
    spelled = given.lower().replace("_", "-")
    flags = zip(fields, by_flags(fields), strict=True)
    return next((flag(f) for f, named in flags if flag(named) == spelled), None)


def _one_text(info: OperationInfo | None) -> str | None:
    """The operation's positional word that may be any text, as its help calls it, if it has one."""
    fields = describe(info.params_cls) if info is not None else ()
    return next((flag(f) for f in fields if f.positional and f.type is str and not f.choices), None)


def _field_help(f: FieldInfo) -> str:
    text = f.help or ""
    if f.secret:
        text += " (a secret; pass - to type it hidden)"
    if f.piped:
        text += " (pass - to read it from stdin)"
    if f.required:
        text += " (required)"
    elif not f.required and f.default not in (None, (), [], {}):  # empty says nothing
        text += f" (default: {f.default})"
    if f.rest:
        text += f" (after `{PASS_ON}`, options too; toft's own flags go before `{PASS_ON}`)"
    elif list_type(f.type) is not None:
        text += " (several: " + ("one word each)" if f.positional else "repeat the flag)")
    elif _takes_pairs(f):
        text += " (KEY=VALUE, repeat the flag; or one JSON object)"
    return text.strip().replace("%", "%%")  # argparse fills %(...)s in help: keep a % as typed


def _takes_pairs(f: FieldInfo) -> bool:
    """A mapping field that takes KEY=VALUE flags, explain's `params` too (the fallback for
    its operation's own flags)."""
    return pairs_type(f.type) is not None and not f.positional


def _add_field(
    p: argparse.ArgumentParser, f: FieldInfo, *, nested: bool = True, prefix: str = PREFIX
) -> None:
    """One argument per field. A list field takes several values: positional words
    (`nargs="*"`) or a repeated flag (`append`); `params.cli_value` reads them, a single JSON
    list included. A mapping field is a repeated flag too: one KEY=VALUE each, or one JSON
    object. A `rest` field takes the plain words after the positionals before it; `main`
    adds every word after `--` (`split_passed`). A `params_of` field (explain's `params`) is
    such a mapping, and the words after its operation are kept for that operation's own
    parser (`_nested`)."""
    dest, help_ = prefix + f.name, _field_help(f)
    many = list_type(f.type) is not None or _takes_pairs(f)
    if f.positional:
        nargs = "*" if many else "?"
        action = p.add_argument(
            dest, nargs=nargs, default=argparse.SUPPRESS, metavar=flag(f), help=help_
        )
        action.toft_required = f.required  # type: ignore[attr-defined]  # usage shows it bare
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
    if f.params_of and nested:
        of = f.params_of.upper()
        whose = "the call's" if f.kept_by else f"{of}'s"
        p.add_argument(
            REST,
            nargs=argparse.REMAINDER,
            metavar="--PARAM VALUE",
            help=f"{whose} own flags, as its own command takes them, e.g. --name x (to list "
            f"them: {p.prog} {of} --help)",
        )


def _fill(op: argparse.ArgumentParser, info: OperationInfo, *, nested: bool = True) -> None:
    """An operation's parser: its defaults, the global flags it takes, one argument a field.
    Params that can't be read (a kit's script without its interface) leave `refused`: why, for
    its help to say and `main` to answer with."""
    op.set_defaults(info=info)
    add_globals(op, top=False, shown=globals_of([info]))
    try:
        fields = describe(info.params_cls)
    except HandlerError as exc:
        op.set_defaults(refused=exc)
        op.epilog = f"{exc.message}. {exc.hint}".replace("%", "%%")
        return
    for f in fields:
        _add_field(op, f, nested=nested)


def _group_help(members: Mapping[str, OperationInfo]) -> str:
    """A command group's operations by name; those with late params (one for each kit) are
    counted, as they may be many."""
    named = sorted(name for name, info in members.items() if not info.late)
    late = len(members) - len(named)
    more = f" and {late} more" if late else ""
    return ", ".join(named) + more


def build_parser(ops: list[OperationInfo]) -> Parser:
    parser = Parser(prog="toft", description="toft: a personal data engineering workbench.")
    parser.add_argument(VERSION, action="store_true", help="print toft's version and exit")
    parser.add_argument(  # `main` reads it, before any parser: as the first word only
        ESCAPED,
        action="store_true",
        help="as the first word: read \\n, \\t, \\\\, \\uXXXX and \\z (nothing) in every other "
        "word, as a command copied from the console is written, so that no shell changes it",
    )
    add_globals(parser, top=True)
    sub = parser.add_subparsers(dest="command", metavar="COMMAND")
    for group, members in sorted(command_groups(ops).items()):
        gp = sub.add_parser(group, help=_group_help(members))
        gp.set_defaults(group_parser=gp)
        add_globals(gp, top=False, shown=globals_of(members.values()))
        opsub = gp.add_subparsers(dest="op", metavar="OPERATION")
        for name, info in sorted(members.items()):
            dashed = [name.replace("_", "-")] if "_" in name else []  # `fetch-many` works too
            _add_operation(opsub, name, info, dashed)
    for command in TOP_COMMANDS:
        added = sub.add_parser(command.name, help=command.help, description=command.help)
        command.add_arguments(added)  # it may say more in its description
    for word in SHORT:
        if (info := short_for(word, ops)) is not None:
            _add_operation(sub, word, info, beside=BESIDE.get(word))
    return parser


def _add_operation(
    to: argparse._SubParsersAction[Any],
    word: str,
    info: OperationInfo,
    aliases: Sequence[str] = (),
    beside: Beside | None = None,
) -> None:
    def fill(op: argparse.ArgumentParser) -> None:
        _fill(op, info)
        if may_delete(info):
            op.add_argument(CONFIRM, dest=CONFIRMED, action="store_true", help=confirm_help(info))
        if beside is not None:
            beside.add_arguments(op)

    to.add_parser(
        word,
        aliases=list(aliases),
        # argparse fills %(...)s in a listed help, not in a description without %(prog)
        help=info.help.replace("%", "%%"),
        description=f"{info.help} {info.more_help}".rstrip(),
        fill=fill,
    )


# -- running a command -----------------------------------------------------------------------


def _usage(operation: str, hint: str, *, as_json: bool, help_of: argparse.ArgumentParser) -> int:
    """No operation given: its group's help, or INVALID_ARGS with --json."""
    if not as_json:
        help_of.print_help(sys.stderr)
        return 2
    error = _invalid_args("no command given", hint)
    return render(failed_result(operation, error), as_json=True, fields=[])


def _escape_what_cannot_be_shown() -> None:
    """A pipe on Windows takes the console's code page: a character it lacks is printed as an
    escape (`\\u2603`), never a crash after the command ran."""
    for stream in (sys.stdout, sys.stderr):
        if isinstance(stream, io.TextIOWrapper):
            stream.reconfigure(encoding=letters_of_pipe(stream), errors="backslashreplace")


def _raise_on_sigterm(signum: int, frame: object) -> NoReturn:
    raise Terminated


def _wants_json(argv: Sequence[str]) -> bool:
    """Whether --json is among `argv` as the parser reads the global flags (never a value
    that spells it, a word after `--`, or `--js`): for an error found before a command's own
    flags are read."""
    pre = argparse.ArgumentParser(add_help=False, allow_abbrev=False, exit_on_error=False)
    for g in GLOBALS:
        pre.add_argument(g.spelled, action="store" if g.takes_value else "store_true")
    try:
        return bool(getattr(pre.parse_known_args(list(argv))[0], JSON.name))
    except argparse.ArgumentError:
        return False


# what may write to a lake table that its own words don't name
_WRITES_SOMEWHERE = frozenset({"pipeline.run", "runs.preset_run", "runs.rerun"})


@dataclass
class _Typed:
    """The command that was read, for what toft says when it is stopped."""

    info: OperationInfo
    args: argparse.Namespace
    ops: list[OperationInfo]
    specs: Sequence[ModuleSpec]  # the modules that these are of
    is_answered: bool = False  # what is left is to close the session

    def answered(self, code: int) -> int:
        """`code`, of an answer that is printed."""
        self.is_answered = True
        return code

    def at_level(self) -> OnLevel:
        # read by then, as the words after an operation may name the tenant too. The tenant ones
        # take none: their answers are about the tenant that they name
        return OnLevel(self.args.tenant if self.info.needs_tenant else None, self.ops)

    def on_level(self, answer: ExecutionResult) -> ExecutionResult:
        return self.at_level()(answer)

    def writes_to(self) -> str | None:
        """The lake table that the call writes to (TABLE: its words don't say which), or None."""
        given = _under(self.args, PREFIX)
        if given.get("dry_run"):
            return None
        if self.info.name in _WRITES_SOMEWHERE:
            return "TABLE"
        fields = describe(self.info.params_cls)
        made = (given.get(f.name) for f in fields if f.makes and f.complete == LAKE_TABLE)
        return next((str(table) for table in made if table), None)


def _stopped(
    exc: KeyboardInterrupt | Terminated, operation: str, typed: _Typed | None, *, as_json: bool
) -> int:
    """Ctrl-C (exit 130) or SIGTERM (exit 143): `interrupted` or `terminated` on stderr, with a hint
    when the call may have written to a lake by then, or with --json the result contract of the run
    it stopped (or of none: a prompt, say). A call that had ended by then gives its own result: the
    Dispatcher said so. One whose answer is printed already has no other."""
    terminated = isinstance(exc, Terminated)
    if typed is not None and typed.is_answered:
        print("terminated" if terminated else "interrupted", file=sys.stderr)
        return EXIT_TERMINATED if terminated else EXIT_INTERRUPTED
    done = ended_run(exc, operation)
    if done is not None:
        if as_json:
            render(done if typed is None else typed.on_level(done), as_json=True)
        else:
            print("terminated" if terminated else "interrupted", file=sys.stderr)
        return EXIT_TERMINATED if terminated else EXIT_INTERRUPTED
    run_id = cancelled_run(exc)
    table = typed.writes_to() if typed is not None and run_id else None
    if not run_id:
        hint = "Nothing ran: run the command again."
    else:
        hint = "The run was cancelled part way, and what it had done by then stays done. "
        hint += (
            f"Look first whether its rows are in the lake (the table's versions: toft dataset "
            f"history {table}): only if they are not, run the command again."
            if table
            else "If it writes, look first whether it went through (a lake table's versions: toft "
            "dataset history TABLE), then run the command again."
        )
    error = HandlerError(
        ErrorCategory.EXTERNAL,
        "INTERRUPTED",
        f"stopped by {'SIGTERM' if terminated else 'Ctrl-C'} before it finished",
        hint,
    )
    result = failed_result(operation, error, run_id=run_id)
    result = result if typed is None else typed.on_level(result)
    if as_json:
        render(result, as_json=True)
    else:
        print("terminated" if terminated else "interrupted", file=sys.stderr)
        if table:
            print(f"hint: {result.errors[0].hint}", file=sys.stderr)
    return EXIT_TERMINATED if terminated else EXIT_INTERRUPTED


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


def _run(typed: _Typed) -> int:
    args, info, ops, on_level = typed.args, typed.info, typed.ops, typed.on_level
    specs = typed.specs
    fields = describe(info.params_cls)
    raw = _under(args, PREFIX)
    runner: Runner | None = None
    finder: NameFinder | None = None
    if info.value_required:  # the CLI never has a value: refused before a prompt or a session
        refused = value_required_error(info.name, info.value_required)
        return render(failed_result(info.name, refused), as_json=args.json, fields=fields)

    nested: _Nested | None = None
    said = fields  # what an error names by flag: none for one phrased for the CLI already
    ask = False
    try:
        try:
            said = []  # what OPERATION's own command says of its words
            _take_globals(args, fields)  # they may say the tenant, for the runner
            runner = runner_for(info.needs_tenant, args, specs) if _of_kept(fields) else None
            nested = _nested(args, raw, fields, ops, runner)
            said = fields
            raw = _split_file_name(read_stdin(raw, fields), fields)
            runner = runner or runner_for(info.needs_tenant, args, specs)
            # the command's own runner lists names too; a tenant command has no session
            own = LazyRunner(given=runner)
            if info.needs_tenant:
                finder = NameFinder(specs, ops, in_tenant=own)
            else:
                finder = NameFinder(specs, ops, in_tenant=LazyRunner(), tenantless=own)
            ask = not args.json and interactive()
            if ask:
                had = set(raw)
                ask_missing(raw, fields, finder)
                if nested is None and set(raw) != had:  # OPERATION was typed in just now
                    said = []
                    nested = _nested(args, raw, fields, ops, runner)
            if nested is not None:
                said = describe(nested.info.params_cls)  # its fields, by its own flags
                if nested.kept is not None:
                    said = by_flags(said)
                raw[nested.field.name] = _typed(nested, finder, ask=ask)
        except HandlerError as exc:
            failed = failed_result(info.name, exc)
            return typed.answered(render(failed, as_json=args.json, fields=said, on_level=on_level))
        shown = fields
        if nested is not None:  # what the call says of its params names their flags too
            names = {f.name for f in fields}
            shown = [*fields, *(f for f in said if f.name not in names)]
        result = _call(runner, info, raw, args, on_level)
        if ask and finder is not None and (again := asked_after(result, raw, fields, finder)):
            result = _call(runner, info, again, args, on_level)
        if ask and isinstance(runner, Session):  # somebody typed it
            worked_in(toft_home(), runner.context.name)
        if not info.needs_tenant and (ignored := _flags_ignored(args)) is not None:
            result = _with_warning(result, ignored)
        if info.returns is Returns.CURSOR:
            return typed.answered(_fetched(runner, result, args.json, shown, on_level))
        value = result.value if info.returns is not Returns.REPORT else None
        preview = info.returns is Returns.PREVIEW
        how = {"fields": shown, "value": value, "preview": preview, "on_level": on_level}
        how["shows_first"] = {} if raw.get("wide") else info.shows_first
        none_found = info.none_found and typed.at_level().text(info.none_found)
        return typed.answered(render(result, as_json=args.json, none_found=none_found, **how))
    finally:
        if finder is not None:
            finder.close()
        if runner is not None:
            runner.close()


def _call(
    runner: Runner,
    info: OperationInfo,
    given: Mapping[str, Any],
    args: argparse.Namespace,
    on_level: ToLevel,
) -> ExecutionResult:
    """The operation's result; of one that deletes for good, once a person at a terminal said yes to
    what it would delete (`held_back`)."""
    call = functools.partial(runner.dispatch, info.name, from_cli=True)
    if may_delete(info) and not getattr(args, CONFIRMED):
        try:
            given = runner.meant(info.name, given) if isinstance(runner, Session) else given
        except HandlerError as exc:
            return failed_result(info.name, exc)
        if (instead := held_back(info, given, call, on_level)) is not None:
            return instead
    return call(**given)


@dataclass
class _Nested:
    """The params of the operation a `params_of` field names (`toft runtimes explain
    OPERATION --name x`), from the words after it, parsed by that operation's own parser."""

    field: FieldInfo  # the field that holds them
    info: OperationInfo  # the operation they are for
    raw: dict[str, Any]  # its fields, as its own command line gave them
    kept: Mapping[str, Any] | None = None  # of a kept call: its params, and which to give again


def _of_kept(fields: list[FieldInfo]) -> bool:
    """Whether the params are those of a call kept earlier, which a session has to read."""
    return any(f.kept_by for f in fields)


def _kept(
    runner: Runner, f: FieldInfo, raw: dict[str, Any], ops: list[OperationInfo]
) -> tuple[OperationInfo | None, Mapping[str, Any] | None]:
    """The operation of the kept call that a `kept_by` field's params are for, and what its read
    says of them: those that are kept, and which have to be given again. What was named by a
    shortcut or the start of an id is `raw`'s whole name from here on, and a preset is the one
    saved then (`SEEN_AT`): another run may start meanwhile, and a preset be saved again, while a
    terminal asks for a secret."""
    named = f.params_of or ""
    if named not in raw:
        return None, None
    given = {k: raw[k] for k in (named, SEEN_AT) if k in raw}
    found = runner.dispatch(f.kept_by or "", **given).raise_for_error()
    raw.update({k: found.report[k] for k in (named, SEEN_AT) if k in found.report})
    return _operation(ops, found.report["operation"]), found.report


def _take_globals(args: argparse.Namespace, fields: list[FieldInfo]) -> None:
    """Take the global flags typed among the words after a kept call: which tenant it is in
    is needed to read them. (Any other nested words are parsed whole, with their globals.)"""
    if not _of_kept(fields):
        return
    parser = Parser(add_help=False, own=f"toft {args.command} {args.op}")
    add_globals(parser, top=False)
    words, passed = split_passed(getattr(args, REST, None) or [])
    try:
        found, rest = parser.parse_known_args(words)
    except ArgError as exc:
        raise _invalid_args(exc.message, exc.hint) from None
    vars(args).update(vars(found))
    setattr(args, REST, rest if passed is None else [*rest, PASS_ON, *passed])


def _nested(
    args: argparse.Namespace,
    raw: dict[str, Any],
    fields: list[FieldInfo],
    ops: list[OperationInfo],
    runner: Runner | None = None,
) -> _Nested | None:
    """The words after a `params_of` field's operation, parsed by that operation's own
    parser: its flags, its types, its help. The global flags among them (--json, --tenant,
    --environment) are this command's. None without such a field, for an unknown operation
    (the call reports it, with a close name) or when the params come as JSON (`--params`,
    the fallback, before or after the operation). What its own command refuses is refused
    with the same message and hint, as its own INVALID_PARAMS: the hint names the help of
    its own command, which lists the same flags."""
    f = next((g for g in fields if g.params_of), None)
    kept = None
    if f is not None and f.kept_by and runner is not None:
        target, kept = _kept(runner, f, raw, ops)
    else:
        target = None if f is None else _operation(ops, raw.get(f.params_of or ""))
    if f is None or target is None:
        return None
    own = describe(target.params_cls)
    # the words before the nested ones, as its help is asked for
    before = [
        str(raw[g.name]) if g.name == f.params_of else flag(g) for g in fields if g.positional
    ]
    prog = " ".join(["toft", args.command, args.op, *before])
    command = prog if f.kept_by else f"toft {target.name.replace('.', ' ', 1)}"  # lists its flags
    parser = Parser(prog=prog, description=target.help, own=command)
    _fill(parser, target, nested=False)
    _add_own(parser, f, fields, own)
    rest = list(getattr(args, REST, None) or [])
    try:
        ns, extra = _parse(parser, rest)
    except ArgError as exc:  # what its own command says for the same words, as its error
        args.json = args.json or _wants_json(rest)
        raise _refused(exc.message, exc.hint) from None
    for g in GLOBALS:
        if g.name in vars(ns):
            setattr(args, g.name, getattr(ns, g.name))
    given, by_name = _under(ns, PREFIX), _under(ns, BY_NAME)
    if twice := given.keys() & by_name.keys():
        raise _refused(
            f"`--{min(twice).replace('_', '-')}` is given twice: as a flag and as a word",
            "Give it once.",
        )
    given |= by_name
    for name, value in _under(ns, OWN).items():  # `--params` adds to those before the operation
        raw[name] = [*raw.get(name, []), *value] if name == f.name else value
    if f.name in raw:
        if given or extra:
            raise _invalid_args(
                f"{target.name}'s params came both as flags and as {flag(f)}",
                f"Give them one way: its own flags after {target.name} (see: {prog} --help), "
                f"or one JSON value with {flag(f)}.",
            )
        return None
    if extra:  # refused as its own command refuses them: the flag named, never a value
        _refuse_misplaced(args, extra, fields)
        valid = operation_flags(target, by_flags(own) if f.kept_by else own)
        raise _refused(*_unrecognized(extra, target, command, valid))
    return _Nested(f, target, given, kept)


def _add_own(
    parser: argparse.ArgumentParser, f: FieldInfo, fields: list[FieldInfo], own: list[FieldInfo]
) -> None:
    """To the parser of the words after an operation, what this command takes among them: the
    flag of `f`, its params as one JSON value; the yes/no flags (`--confirm` after a run's id);
    and, of a kept call, a flag for each word, as the words before it need not be typed again.
    A flag that one of the operation's `own` fields has is the operation's."""
    taken = {t.name for t in own}
    switches = [g for g in fields if is_bool(g) and not g.positional]
    for g in (f, *switches):
        if g.name not in taken:
            _add_field(parser, g, nested=False, prefix=OWN)
    if f.kept_by:
        for t in by_flags(t for t in own if t.positional):
            _add_field(parser, t, nested=False, prefix=BY_NAME)


def _under(ns: argparse.Namespace, prefix: str) -> dict[str, Any]:
    """The fields a parser read into the dests of `prefix`."""
    return {k[len(prefix) :]: v for k, v in vars(ns).items() if k.startswith(prefix)}


def _refuse_misplaced(args: argparse.Namespace, extra: list[str], fields: list[FieldInfo]) -> None:
    """INVALID_ARGS for a flag of this command after the operation, whose own flags go there:
    where it goes, never its value."""
    word = next((w.split("=", 1)[0] for w in extra if w.startswith("-")), "")
    if any(word == flag(g) for g in fields if not g.positional):
        command = f"toft {args.command} {args.op}"
        shown = " ".join(flag(g) for g in fields if g.positional)
        value = word[2:].replace("-", "_").upper()
        raise _invalid_args(
            f"`{word}` is a flag of {command}: after the operation come the operation's own",
            f"It goes before the other words: {command} {word} {value} {shown} ...",
        )


def _refused(message: str, hint: str) -> HandlerError:
    """What the operation's own command says of its words, as INVALID_PARAMS: the words are
    the operation's params."""
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_PARAMS", message, hint)


def _operation(ops: list[OperationInfo], name: object) -> OperationInfo | None:
    return next((o for o in ops if o.name == name), None)


def _typed(nested: _Nested, finder: NameFinder, *, ask: bool) -> dict[str, Any]:
    """The nested params, typed as the operation's own call types them: its INVALID_PARAMS
    when they don't fit. Missing ones are asked for in a terminal; `-` reads a secret. Of a
    kept call only those it dropped are missing, and of one kept for later none is that
    history keeps no value of."""
    cls = nested.info.params_cls
    fields = describe(cls)
    raw = _split_file_name(read_stdin(dict(nested.raw), fields), fields)
    if nested.kept is not None:
        left_out = ask_again(raw, fields, nested.kept, finder) if ask else {}
        parsed = parse_part(cls, raw, {f.name for f in fields}, from_cli=True)
        return {k: getattr(parsed, k) for k in raw} | left_out
    later = given_again(cls) if nested.field.for_later else {}
    if ask:
        ask_missing(raw, [f for f in fields if f.name not in later], finder)
    parsed = parse_part(cls, raw, later, from_cli=True) if later else parse(cls, raw, from_cli=True)
    return {k: getattr(parsed, k) for k in raw}


# a file named as FileSource names it in a scope, or as one on a profile's server is
FILE_FIELDS = frozenset({"scope", "dir", "name"})
REMOTE_FIELDS = frozenset({"profile", "dir", "name"})


def _split_file_name(raw: dict[str, Any], fields: list[FieldInfo]) -> dict[str, Any]:
    """A file given as one DIR/NAME argument (`toft files fetch-all landing 2026/12/a.csv`),
    split at its last `/` into `dir` and `name`, for an operation that names a file by scope,
    folder and name (`FileSource`), or by a profile, a folder on its server and a name, when
    `--dir` was not given. A server has a top folder (`/a.csv`), a scope names none.
    INVALID_ARGS when either part is empty; the message never repeats what was typed."""
    name = raw.get("name")
    known = {f.name for f in fields}
    in_scope = known >= FILE_FIELDS
    if not (in_scope or known >= REMOTE_FIELDS) or "dir" in raw:
        return raw
    if not isinstance(name, str) or "/" not in name:
        return raw
    folder, leaf = split_dir_name(name)
    if not in_scope:
        folder = folder or "/"
    if not folder or not leaf:
        fix = (
            "(no leading or trailing /); a file in the scope's top folder is just its name."
            if in_scope
            else "(no trailing /)."
        )
        raise _invalid_args(
            "NAME has an empty folder or file name",
            f"Give the folder and the file name, e.g. 2026/12/orders.csv {fix}",
        )
    return {**raw, "dir": folder, "name": leaf}


def _fetched(
    runner: Runner,
    result: ExecutionResult,
    as_json: bool,
    fields: list[FieldInfo],
    on_level: ToLevel,
) -> int:
    """A cursor (fetch-many) can't outlive the command: in a terminal it shows each batch
    and asks for more; with --json or outside a terminal it shows the first batch only.
    Either way it is closed here, so its run is finished."""
    show = functools.partial(render, as_json=as_json, fields=fields, on_level=on_level)
    cursor = result.report.get("cursor") if result.ok else None
    if cursor is None or result.report.get("done", True):  # failed, or closed already
        return show(result, value=result.value)
    if as_json or not interactive():
        final = runner.close_cursor(str(cursor))
        final = dataclasses.replace(final, warnings=(*result.warnings, *final.warnings))
        return show(final, value=result.value)
    show(result, value=result.value)
    while not result.report.get("done", True):
        if not ask_for_more():
            return issues(as_cli(runner.close_cursor(str(cursor)), fields, on_level))
        result = runner.next_batch(str(cursor))
        # the last one reports all of it again, and the first rows said the days
        report = {name: value for name, value in result.report.items() if name != "dates"}
        result = dataclasses.replace(result, report=report)
        show(result, value=result.value if result.ok else None)
    return exit_code(result)


def _with_warning(result: ExecutionResult, warning: Issue) -> ExecutionResult:
    return dataclasses.replace(result, warnings=(warning, *result.warnings))


def _complete(words: list[str], specs: Sequence[ModuleSpec] | None) -> int:
    """`toft _complete WORDS...`: one candidate a line, in UTF-8. bash gives the line instead
    (`--bash LINE BREAKS`) and gets each as the line takes it, and PowerShell the words after
    `--escaped`: it has a place for what an id is of, which it gets after a tab. A module that
    breaks a rule offers nothing (the command itself says why); a bug is one line on stderr, which
    the scripts drop, naming where it happened, never its message (it may hold what was typed)."""
    unix_lines(encoding="utf-8")
    try:
        if escaped := words[:1] == [ESCAPED]:
            words = unescaped(words[1:])
        typed = read_line(*words[1:]) if words[:1] == ["--bash"] and len(words) == 3 else None
        specs = modules.given(specs)
        found = complete(typed.words if typed else words, operations(specs), specs)
        if typed:
            offered = [typed.goes_on(name) for name in found if typed.takes(name)]
        else:
            offered = [f"{name}\t{of}" if of and escaped else name for name, of in found.items()]
    except HandlerError:
        offered = []
    except Exception as exc:  # the boundary: Tab must never print a traceback
        frame = traceback.extract_tb(exc.__traceback__)[-1]
        where = f"{Path(frame.filename).name}:{frame.lineno}"
        print(f"toft _complete: {type(exc).__name__} at {where}", file=sys.stderr)
        return EXIT_OTHER
    print("\n".join(offered))
    return 0


def _parse(
    parser: argparse.ArgumentParser, argv: list[str]
) -> tuple[argparse.Namespace, list[str]]:
    """The parsed arguments and the words left over. For an operation that passes words on (a
    `rest` field), the words after the first `--` are added to it as they are, and for one that
    takes another's words, to those, `--` with them (`_nested` reads it); for any other, `--` is
    read as argparse reads it."""
    head, tail = split_passed(argv)
    if tail is None:
        return parser.parse_known_args(argv)
    args, extra = parser.parse_known_args(head)
    info: OperationInfo | None = getattr(args, "info", None)
    fields = () if info is None or info.late else describe(info.params_cls)
    of = next((f for f in fields if f.params_of), None)
    if of is not None and hasattr(args, REST) and hasattr(args, f"{PREFIX}{of.params_of}"):
        setattr(args, REST, [*(getattr(args, REST) or []), PASS_ON, *tail])
        return args, extra
    rest = passed_on(info)
    if rest is None:
        return parser.parse_known_args(argv)
    dest = PREFIX + rest.name
    setattr(args, dest, [*getattr(args, dest, []), *tail])
    return args, extra


def read_words(info: OperationInfo, words: list[str]) -> dict[str, Any] | None:
    """The params the CLI gives `info`'s operation for the words of its command, typed as its
    call types them; None when it refuses them. Nothing is asked and nothing runs."""
    fields = describe(info.params_cls)
    try:
        args, extra = _parse(build_parser([info]), words)
        if extra:
            return None
        raw = _under(args, PREFIX)
        raw = _split_file_name(raw, fields)
        parsed = parse_part(info.params_cls, raw, {f.name for f in fields}, from_cli=True)
    except (ArgError, HandlerError):
        return None
    return {k: getattr(parsed, k) for k in raw}


def main(argv: Sequence[str] | None = None, specs: Sequence[ModuleSpec] | None = None) -> int:
    """`toft ARGV...` and its exit code. `specs` are the modules that the call has, as a `Session`
    takes them: toft's own (`toft.modules.MODULES`) by default, which nothing reads before this.
    The module `tenant` is in every list, as `TenantCommands` says."""
    argv = list(sys.argv[1:] if argv is None else argv)
    _escape_what_cannot_be_shown()
    if argv[:1] == ["_complete"]:
        return _complete(argv[1:], specs)
    if argv[:1] == [ESCAPED]:
        try:
            argv = unescaped(argv[1:])
        except HandlerError as exc:
            return render(failed_result("toft", exc), as_json=JSON.spelled in argv)
    as_json, operation = _wants_json(argv), "toft"
    typed: _Typed | None = None
    on_main = threading.current_thread() is threading.main_thread()  # signal needs it
    previous = signal.signal(signal.SIGTERM, _raise_on_sigterm) if on_main else None
    try:
        try:
            specs = modules.given(specs)
            ops = operations(specs)
        except HandlerError as exc:  # a module that breaks a rule: its fix, not a traceback
            return render(failed_result("toft", exc), as_json=as_json)
        parser = build_parser(ops)
        try:
            args, extra = _parse(parser, argv)
            if (refused := getattr(args, "refused", None)) is not None:
                return render(failed_result(args.info.name, refused), as_json=args.json)
            if args.escaped:
                raise ArgError(*_late_escaped())
            if extra:
                _unknown_args(args, extra, ops)
        except ArgError as exc:
            error = _invalid_args(exc.message, exc.hint)
            return render(failed_result("toft", error), as_json=as_json)
        as_json = args.json
        if args.version:
            say(f"toft {toft.__version__}")
            return 0
        if args.command is None:
            if as_json:
                return _usage("toft", "Run: toft --help", as_json=True, help_of=parser)
            parser.print_help()
            return 0
        try:
            refuse_script_in_checkout()
        except HandlerError as exc:
            return render(failed_result("toft", exc), as_json=as_json)
        if (command := top_command(args.command)) is not None:
            operation = command.name
            return command.run(args, specs)
        info: OperationInfo | None = getattr(args, "info", None)
        if info is None:
            hint = f"Run: toft {args.command} --help"
            return _usage(args.command, hint, as_json=as_json, help_of=args.group_parser)
        if (beside := BESIDE.get(args.command)) is not None:
            given = _under(args, PREFIX)
            named = [flag(f) for f in describe(info.params_cls) if f.name in given]
            try:
                done = beside.run(args, named, specs)
            except HandlerError as exc:
                return render(failed_result(args.command, exc), as_json=as_json)
            if done is not None:
                result, said = done
                if as_json:
                    return render(result, as_json=True)
                if said:
                    say(said)
                return 0
        info = meant(info, bool(_under(args, PREFIX)), ops)
        operation, typed = info.name, _Typed(info, args, ops, specs)
        return _run(typed)
    except (KeyboardInterrupt, Terminated) as exc:
        if typed is not None:  # --json may stand among the words after a run's id
            as_json = typed.args.json
        return _stopped(exc, operation, typed, as_json=as_json)
    finally:
        if on_main:
            signal.signal(signal.SIGTERM, previous)


__all__ = ["build_parser", "main"]
