"""Commands: every operation a page may run, each with the form its typed params make
(`params.describe`), and the start of a call that is valid and, where it deletes or replaces
something, confirmed. The form holds the CLI's defaults and rules: `problems_in` reads its
text as the command line's words are read, and says what is wrong by its field.

A page runs no operation whose answer is data for code (a fetch, a write of rows), and none
that `toft --help` does not list."""

from __future__ import annotations

import json
import re
from collections.abc import Mapping, Sequence
from typing import Any

from toft.api import cell
from toft.cli.flags import is_bool
from toft.console.screens.base import Action, Asked, Report, Route
from toft.contracts import ExecutionResult, Issue, Status
from toft.core.config import type_text
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.params import FieldInfo, describe, list_type, pairs_type, parse, problems_in
from toft.core.redact import redact
from toft.dispatch import OPERATION_NAMES, Handler, OperationInfo, Returns
from toft.modules import MODULES

NAMES_SHOWN = 50  # names in one answer
ROWS_SHOWN = 200  # rows of each table of a report
REPORT_MAX = 512 * 1024  # characters of a report a page takes
ONCE_MAX = 64
ARTIFACT = "artifact"  # the `complete` of a field that takes an artifact


# -- which operations a page runs ------------------------------------------------------------------


def why_not(info: OperationInfo) -> str | None:
    """Why no page runs an operation that a session has; None when it does."""
    if info.value_required is not None:
        return "it takes rows, which only code can give it"
    if info.returns in (Returns.VALUE, Returns.CURSOR):
        return "its answer is rows for code, and no page shows them"
    return None


def offered(asked: Asked, name: str) -> OperationInfo:
    """The operation `name`, refused when no page runs it."""
    infos = {info.name: info for info in asked.operations()}
    info = infos.get(name)
    if info is None:
        near = did_you_mean(name, [n for n, i in infos.items() if why_not(i) is None])
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "UNKNOWN_OPERATION",
            "a level has no operation of that name",
            f"{near} Pick one with Ctrl+K; toft --help lists every command.".lstrip(),
        )
    if (why := why_not(info)) is not None:
        group, _, verb = name.partition(".")
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "OPERATION_NOT_OFFERED",
            f"the console does not run {name}: {why}",
            f"Run it in a notebook (s.{group}.{verb}(...)) or a terminal (toft {group} {verb}).",
        )
    return info


def commands(asked: Asked) -> Report:
    """Every operation a page runs, with its help."""
    return {
        "operations": [
            {"name": info.name, "help": info.help, "tier": info.safety_tier, "in": info.runs_in}
            for info in sorted(asked.operations(), key=lambda info: info.name)
            if why_not(info) is None
        ]
    }


# -- an operation's form ---------------------------------------------------------------------------


def form(asked: Asked) -> Report:
    info = offered(asked, asked.path["operation"])
    return {
        "name": info.name,
        "help": info.help,
        "about": _about(info.name),
        "tier": info.safety_tier,
        "does": _does(info),
        "in": info.runs_in,
        "dry_run": info.dry_run,
        "fields": [field_of(f) for f in describe(info.params_cls)],
    }


def _handler(operation: str) -> type[Handler]:
    return next(h for m in MODULES for h in m.handlers if h.name == operation)


def _does(info: OperationInfo) -> str:
    """What the operation does to what is there, for a person to know before they fill it in. Its
    tier alone doesn't say: `notebook.stop` is S0, and what the kernels hold is gone."""
    if info.asks_first:
        return "loses"  # it asks before each call
    if info.safety_tier != "S0" or any(f.asks_first for f in describe(info.params_cls)):
        return "changes"
    return "reads" if _handler(info.name).reads_only else "keeps"


def _about(operation: str) -> str:
    """What `toft GROUP VERB --help` says after its first line; "" when that is all."""
    _, _, more = (_handler(operation).__doc__ or "").strip().partition("\n")
    return "\n".join(line.strip() for line in more.strip().splitlines())


def field_of(f: FieldInfo) -> Report:
    """A field as a form shows it. `kind` is how it is typed: `text`, a `choice`, a `flag`
    (off until it is set), a `list` (one text for each value) or `pairs` (a KEY=VALUE for
    each)."""
    source = next((m.names[f.complete] for m in MODULES if f.complete in m.names), None)
    return {
        "name": f.name,
        "kind": kind_of(f),
        "type": type_text(f.type),
        "required": f.required,
        "default": default_text(f),
        "help": f.help,
        "choices": choices_of(f),
        "secret": f.secret,
        "confirm": f.confirm,
        # what a terminal asks for: the form shows it with the required ones
        "asked": f.required or f.ask or f.positional,
        "names": source is not None or f.complete == OPERATION_NAMES,
        "names_need": [] if source is None else [*source.given, *source.maybe],
        "names_typed": source is not None and source.typed is not None,
    }


def choices_of(f: FieldInfo) -> list[str]:
    if f.choices:
        return [str(c) for c in f.choices]
    return ["yes", "no"] if is_bool(f) and f.default is not False else []


def kind_of(f: FieldInfo) -> str:
    if choices_of(f):
        return "choice"
    if is_bool(f):
        return "flag"
    if list_type(f.type) is not None:
        return "list"
    return "text" if pairs_type(f.type) is None else "pairs"


def default_text(f: FieldInfo) -> str | None:
    """The default as a person types it; None when leaving the field out gives nothing."""
    if f.required or f.default is None or f.default in ("", [], (), {}):
        return None
    if isinstance(f.default, bool):
        return "yes" if f.default else "no"
    return cell(f.default)


def names(asked: Asked) -> Report:
    """The names a field takes: those that start with what is typed, then those that hold it."""
    info = offered(asked, asked.path["operation"])
    wanted = asked.given.get("field")
    f = next((f for f in describe(info.params_cls) if f.name == wanted and not f.secret), None)
    if f is None:
        raise invalid("the operation has no such field", "Reload the page.")
    typed = str(asked.given.get("typed", "")).strip()
    if f.complete == ARTIFACT:
        return _artifacts(asked, typed)
    found = asked.names(f, _object(asked.given.get("given", "{}")), typed)
    key = typed.casefold()
    left = [name for name in found if key in name.casefold()]
    left.sort(key=lambda name: not name.casefold().startswith(key))  # else by name, as they came
    return {"names": left[:NAMES_SHOWN], "more": len(left) > NAMES_SHOWN}


def _artifacts(asked: Asked, typed: str) -> Report:
    """Artifacts by part of a name, the best first (the newest before any text): a level may have
    more than can be listed at each key."""
    most: Report = {"limit": NAMES_SHOWN + 1}
    if typed:
        rows = asked.read("artifacts.search", text=typed, part=True, **most)["artifacts"]
    else:
        rows = asked.read("artifacts.find", level="all", **most)["artifacts"]
    found = list(dict.fromkeys(row["name"] for row in rows))
    return {"names": found[:NAMES_SHOWN], "more": len(rows) > NAMES_SHOWN}


def _object(text: Any) -> dict[str, Any]:
    try:
        found = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        found = None
    if not isinstance(found, dict):
        raise invalid("`given` is no JSON object", "Reload the page.")
    return found


def invalid(message: str, hint: str) -> HandlerError:
    return HandlerError(ErrorCategory.INVALID_INPUT, "INVALID_REQUEST", message, hint)


# -- starting one ----------------------------------------------------------------------------------


def start(asked: Action) -> Report:
    """Start the call, or say what keeps it from starting: `problems`, each on its field, or
    `asks`, what it deletes or replaces. The page starts it again with those sentences in
    `confirmed`, so what the owner confirmed is what this call does."""
    info = offered(asked, asked.path["operation"])
    params, once = asked.given.get("params", {}), asked.given.get("once")
    if not isinstance(params, dict) or not (isinstance(once, str) and 0 < len(once) <= ONCE_MAX):
        raise invalid("a start needs `params` and `once`", "Reload the page.")
    said: Report = {"problems": [], "asks": [], "started": None}
    if problems := problems_in(info.params_cls, params, from_cli=True):
        found = [{"field": p.field, "message": p.message, "hint": p.fix} for p in problems]
        return {**said, "problems": found}
    asks = asks_of(info, params)
    if asks and asked.given.get("confirmed") != asks:
        return {**said, "asks": asks}
    return {**said, "started": asked.start(info.name, params, once).id}


def asks_of(info: OperationInfo, given: Mapping[str, Any]) -> list[str]:
    """What the call deletes, stops or replaces, a sentence each; nothing for a dry run."""
    params = parse(info.params_cls, given, from_cli=True)
    if getattr(params, "dry_run", False):
        return []
    of_fields = [
        text
        for f in describe(info.params_cls)
        for value, text in f.asks_first
        if getattr(params, f.name) == value
    ]
    return [*([info.asks_first] if info.asks_first else []), *of_fields]


def started(asked: Asked) -> Report:
    """How a started call goes: its run, as soon as history has it, and its answer, once it
    ended."""
    call = asked.started(asked.path["started_id"])
    said: Report = {"operation": call.operation, "ended": call.ended, "run_id": None}
    if call.token is not None:  # none for an operation that history leaves out
        try:
            found = asked.read("runs.list", session=call.token, limit=1)["runs"]
        except HandlerError as exc:  # how the call went is known all the same
            found = []
            asked.warnings.append(Issue.from_error(exc))
        said["run_id"] = found[0]["run_id"] if found else None
    if call.failure is not None:
        said |= {"status": Status.FAILED, "report": {}, "cut": {}, "errors": [_error(call.failure)]}
    if call.result is not None:
        asked.warnings += call.result.warnings
        fields = next(i.params_cls for i in asked.operations() if i.name == call.operation)
        said |= answer(call.result, describe(fields))
    return said


def answer(result: ExecutionResult, fields: Sequence[FieldInfo]) -> Report:
    """A result as its form shows it."""
    report, cut = report_shown(result.own_report())
    return {
        "status": result.status,
        "report": report,
        "cut": cut,
        "errors": [_error(e, blamed(e, fields)) for e in result.errors],
    }


def _error(error: Issue, field: str | None = None) -> Report:
    return {"code": error.code, "message": error.message, "hint": error.hint, "field": field}


def blamed(error: Issue, fields: Sequence[FieldInfo]) -> str | None:
    """The field an error is about: the one a terminal would ask for after it, or the first a
    refusal of the params names."""
    after = next((f.name for f in fields if error.code in f.ask_after), None)
    if after is not None or error.code != "INVALID_PARAMS":
        return after
    named = re.findall(r"`(?:--)?([a-z][a-z0-9_-]*)`", error.message)
    known = {f.name for f in fields}
    return next((n for n in (n.replace("-", "_") for n in named) if n in known), None)


def report_shown(report: Mapping[str, Any]) -> tuple[Report | None, dict[str, int]]:
    """A report as a page shows it, and how many rows each table had that was cut; None for
    one too large to show. Text that looks like a secret is hidden, whatever put it there."""
    cut = {k: len(v) for k, v in report.items() if isinstance(v, list) and len(v) > ROWS_SHOWN}
    shown = {k: redacted(v[:ROWS_SHOWN] if k in cut else v) for k, v in report.items()}
    if len(json.dumps(shown, default=str)) > REPORT_MAX:
        return None, {}
    return shown, cut


def redacted(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, Mapping):
        return {key: redacted(each) for key, each in value.items()}
    if isinstance(value, list | tuple):
        return [redacted(each) for each in value]
    return value


ROUTES = (
    Route("GET", "commands", commands),
    Route("GET", "commands/{operation}", form),
    Route("GET", "commands/{operation}/names", names, takes=("field", "typed", "given")),
    Route("POST", "commands/{operation}/start", start, takes=("params", "once", "confirmed")),
    Route("GET", "started/{started_id}", started),
)
