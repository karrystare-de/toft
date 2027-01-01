"""Commands: every operation a page may run, each with the form its typed params make
(`params.describe`), and the start of a call that is valid and, where it deletes or replaces
something, confirmed. The form holds the CLI's defaults and rules: `problems_in` reads its
text as the command line's words are read, and says what is wrong by its field.

A page runs no operation whose answer is data for code (a fetch, a write of rows), and none
that `toft --help` does not list."""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from typing import Any

from toft.console.screens.base import Action, Asked, Place, Report, Route
from toft.console.screens.days import DAYS, has_days, settled, shown
from toft.console.screens.drafts import DRAFT, saves
from toft.console.screens.fields import (
    error_said,
    fields_of,
    invalid,
    problem_said,
    read,
    usage,
)
from toft.console.screens.production import weighed
from toft.console.screens.uses import before
from toft.console.screens.verdicts import broken_of
from toft.console.starts import Started, can_cancel, progress_of
from toft.contracts import ExecutionResult, Issue
from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.core.kept import given_again
from toft.core.params import FieldInfo, Wrong, describe, parse, parse_part, problems_in
from toft.core.redact import redact
from toft.core.search import folded, folded_words, holds_words
from toft.dispatch import OperationInfo, Returns, asked_first

NAMES_SHOWN = 50  # names in one answer
GIVEN_ONCE = ("tenant.promote",)  # its answer may hold whole texts of the owner's
ROWS_SHOWN = 200  # rows of each table of a report
REPORT_MAX = 512 * 1024  # characters of a report a page takes
ONCE_MAX = 64
MADE_AGAIN = ("runs.rerun", "runs.preset_run")  # `screens/again.py` has their forms
# without its bytes it makes a dry run alone, so it is not `value_required`: how to give them
TAKES_BYTES = {
    "storage.write_file": "Run it in a notebook: s.storage.write_file(SCOPE, PATH, value=b'...'). "
    "To copy a file in, in a terminal: toft storage copy_in SCOPE SOURCE",
}
STARTS = ("params", "once", "confirmed", DAYS)  # what the page starts a call with
ARTIFACT = "artifact"  # the `complete` of a field that takes an artifact
TWICE = "toft asks twice before this one: nothing has started yet, and no Undo takes it back."


# -- which operations a page runs ------------------------------------------------------------------


def why_not(info: OperationInfo) -> str | None:
    """Why no page runs an operation that a session has; None when it does."""
    if info.name in MADE_AGAIN:
        return "it makes a run's or a preset's call again, in the form of that call"
    if info.value_required is not None:
        return "it takes rows, which only code can give it"
    if info.name in TAKES_BYTES:
        return "it takes bytes, which only code can give it"
    if info.returns in (Returns.VALUE, Returns.CURSOR):
        return "its answer is rows for code, which no form shows"
    if info.needs_terminal:
        return "it opens a program in your terminal, and a page has none"
    return None


def offered(asked: Asked, name: str, again: str | None = None) -> OperationInfo:
    """The operation `name`, refused when no page runs it. `again`: the toft command that makes
    the call it is asked for."""
    infos = {info.name: info for info in asked.operations()}
    info = infos.get(name)
    if info is None:
        near = did_you_mean(name, [n for n, i in infos.items() if why_not(i) is None])
        raise HandlerError(
            ErrorCategory.NOT_FOUND,
            "UNKNOWN_OPERATION",
            "a level has no operation of that name",
            f"{near} Pick one in Tools, or with Ctrl+K; toft --help lists every command.".lstrip(),
        )
    if (why := why_not(info)) is not None:
        here = "Open the run or the preset in Runs and jobs: its form is there."
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "OPERATION_NOT_OFFERED",
            f"the console does not run {name} by itself: {why}"
            if name in MADE_AGAIN
            else f"the console does not run {name}: {why}",
            here if name in MADE_AGAIN else _elsewhere(info, again),
        )
    return info


def _elsewhere(info: OperationInfo, again: str | None) -> str:
    group, _, verb = info.name.partition(".")
    if again:
        return f"Run it in a terminal: {again}"
    if info.needs_terminal:
        return f"Run it in a terminal: toft {group} {verb}"
    if given := info.value_required or TAKES_BYTES.get(info.name):  # no terminal gives it either
        return given
    return f"Run it in a notebook (s.{group}.{verb}(...)) or a terminal (toft {group} {verb})."


def commands(asked: Asked) -> Report:
    """Every operation a page runs, with its help."""
    return {
        "operations": [
            {"name": info.name, "help": info.help, "tier": info.safety_tier, "in": runs_in(info)}
            for info in sorted(asked.operations(), key=lambda info: info.name)
            if why_not(info) is None
        ]
    }


# -- an operation's form ---------------------------------------------------------------------------


def form(asked: Asked) -> Report:
    return form_of(asked, offered(asked, asked.path["operation"]))


def form_of(asked: Asked, info: OperationInfo) -> Report:
    fields = describe(info.params_cls)
    return {
        "name": info.name,
        "usage": usage(info, fields),
        "help": info.help,
        "about": _about(info),
        **does(info),
        "in": runs_in(info),
        "dry_run": info.dry_run,
        "dated": has_days(info),
        "fields": fields_of(fields, asked.modules),
    }


def does(info: OperationInfo) -> Report:
    """What the operation does to what is there, for a person to know before they open it or fill
    it in: the one rule of every page. Its `tier` alone doesn't say: `notebook.stop` is S0, and what
    the kernels hold is gone. `does`: it `loses` something, so it asks before each call; `changes`
    something, or does so when one of `changes_with` asks it to, and reads without; only `reads`;
    or `keeps` what is there, though it may do more than read (a program it starts). No params
    are read here: a kit's are in its script, and the list has a hundred."""
    if info.asks_first:
        what = "loses"
    elif info.safety_tier != "S0" or info.handler.changes_with:
        what = "changes"
    else:
        what = "reads" if info.handler.reads_only else "keeps"
    said = {"tier": info.safety_tier, "does": what}
    return {**said, "changes_with": list(info.handler.changes_with)}


def runs_in(info: OperationInfo) -> str:
    """Where a call runs: `main`, a `runtime`, or `either`, which only the call itself says."""
    return "either" if info.handler.may_be_job else info.runs_in


def _about(info: OperationInfo) -> str:
    """What `toft GROUP VERB --help` says after its first line; "" when that is all."""
    _, _, more = (info.handler.__doc__ or "").strip().partition("\n")
    return "\n".join(line.strip() for line in more.strip().splitlines())


def names(asked: Asked) -> Report:
    """The names a field takes: those that start with what is typed, then those that hold its
    words."""
    info = offered(asked, asked.path["operation"])
    wanted = asked.given.get("field")
    f = next((f for f in describe(info.params_cls) if f.name == wanted and not f.secret), None)
    if f is None:
        raise invalid("the operation has no such field", "Reload the page.")
    typed = str(asked.given.get("typed", "")).strip()
    if f.complete == ARTIFACT:
        return _artifacts(asked, typed)
    found = asked.names(f, _object(asked.given.get("given", "{}")), typed)
    key, words = folded(typed), folded_words(typed)
    left = [name for name in found if holds_words(name, words)]
    left.sort(key=lambda name: not folded(name).startswith(key))  # else by name, as they came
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


# -- starting one ----------------------------------------------------------------------------------


def start(asked: Action) -> Report:
    """Start the call, or say what keeps it from starting: `problems`, each on its field, or
    `asks`, what it deletes or replaces, and which pipelines use that (`uses`). The page starts it
    again with those sentences in `confirmed`, so what the owner confirmed is what this call
    does. `draft`: what is typed in the form, which is a draft until the call ended well."""
    info = offered(asked, asked.path["operation"])
    fields, params, once = filled_in(asked, info, asked.given.get("params", {}))
    if problems := problems_in(info.params_cls, params, from_cli=True):
        found = [problem_said(p, fields[p.field], params.get(p.field)) for p in problems]
        return begun(problems=found)
    day, instead = settled(asked, info, params)
    if instead is not None:
        return begun(**instead)
    call = weighed(asked, info, {**params, **day})
    typed = parse(info.params_cls, call.params, from_cli=True)
    asks = call.asks([*asked_first(info, typed), *before(asked, info.name, typed)])
    if asks := still_asked(info, asks, asked.given.get("confirmed")):
        return begun(asks=asks)
    made = asked.start(
        info.name,
        call.params,
        once,
        call.environment,
        alone=info.needs_level_alone,
        saves=saves(asked, info.name),
    )
    return begun(started=made.id)


def still_asked(info: OperationInfo, asks: list[str], confirmed: Any) -> list[str]:
    """What the owner has yet to say yes to of `asks`, what a call of `info` asks first: nothing
    once `confirmed` has every sentence. One of tier S2 asks twice: once those are confirmed, the
    same ones with `TWICE`."""
    if asks and info.safety_tier == "S2" and confirmed in (asks, whole := [*asks, TWICE]):
        asks = whole
    return [] if confirmed == asks else asks


def once_of(asked: Asked) -> str:
    """The key a page gives with what it starts, so that a request sent twice starts it once."""
    once = asked.given.get("once")
    if not (isinstance(once, str) and 0 < len(once) <= ONCE_MAX):
        raise invalid("what is started once needs `once`", "Reload the page.")
    return once


def filled_in(
    asked: Action, info: OperationInfo, params: Any
) -> tuple[dict[str, FieldInfo], dict[str, Any], str]:
    """What a page sends to start a call of `info`: the operation's fields, the words of those
    that were filled in (`params`), and the call's `once`."""
    once = asked.given.get("once")
    if not (isinstance(once, str) and 0 < len(once) <= ONCE_MAX):
        raise invalid("a start needs `params` and `once`", "Reload the page.")
    return *words_of(info, params), once


def words_of(info: OperationInfo, params: Any) -> tuple[dict[str, FieldInfo], dict[str, Any]]:
    """The fields of `info`, and the words of those a page filled in."""
    if not isinstance(params, dict):
        raise invalid("a form's `params` are its fields by name", "Reload the page.")
    fields = {f.name: f for f in describe(info.params_cls)}
    if not params.keys() <= fields.keys():
        raise invalid("the form has a param the operation does not take", "Reload the page.")
    return fields, {name: read(fields[name], given) for name, given in params.items()}


def for_later(info: OperationInfo, params: Any) -> tuple[dict[str, Any], list[Report]]:
    """What a form holds of a call that is not made now (a preset's, a command's): its values,
    and what is wrong with them. One that is never kept (a secret) may be missing: it is given
    with each call."""
    fields, words = words_of(info, params)
    never = given_again(info.params_cls)
    problems = [
        problem_said(p, fields[p.field], words.get(p.field))
        for p in problems_in(info.params_cls, words, from_cli=True)
        if not (p.kind is Wrong.MISSING and p.field in never)
    ]
    if problems:
        return {}, problems
    part = parse_part(info.params_cls, words, fields, from_cli=True)
    return {name: getattr(part, name) for name in words}, []


def begun(
    *,
    problems: Sequence[Report] = (),
    asks: Sequence[str] = (),
    started: str | None = None,
    days: Report | None = None,
) -> Report:
    """What came of a start: `started`, or what keeps it from that. `days`: its date words are other
    days than the page said (`screens/days.py`)."""
    return {"problems": list(problems), "asks": list(asks), "started": started, "days": days}


def days(asked: Asked) -> Report:
    """What the date words in a form are, for a call that would start now."""
    info = offered(asked, asked.path["operation"])
    return shown(asked, info, words_of(info, asked.given.get("params", {}))[1])


def going(place: Place, path: Mapping[str, str]) -> Report | None:
    """How a call goes that has the level to itself, until it has ended: the level's session
    answers nothing meanwhile."""
    call = place.starts.alone(place.level, path["started_id"])
    said = None if call is None else _said(call)
    # one that ended since: the level's session answers again, and says how it went
    return None if said is None or said["ended"] else said


def _said(call: Started) -> Report:
    return {
        "operation": call.operation,
        "ended": call.ended,
        "run_id": call.run_id,
        "progress": progress_of(call),
        "can_cancel": can_cancel(call),
    }


def started(asked: Asked) -> Report:
    """How a started call goes: its run, as soon as history has it, and its answer, once it
    ended. Until then, of a job that says how far it got: its report so far."""
    call = asked.started(asked.path["started_id"])
    if not call.ended:
        _find_run(asked, call)
    # looked at after that read, which the call may have ended in
    said = _said(call)
    if not said["ended"]:
        return said | _so_far(asked, call)
    # that read may have been too early for its run, and no page asks again once a call ended
    _find_run(asked, call)
    said["run_id"] = call.run_id
    if call.failure is not None:
        said |= {
            "status": call.status,
            "report": {},
            "cut": {},
            "broken": [],
            "errors": [error_said(call.failure, ())],
        }
    if call.result is not None:
        asked.warnings += call.result.warnings
        fields = next(i.params_cls for i in asked.operations() if i.name == call.operation)
        said |= answer(call.result, describe(fields))
    if call.runs_made:
        said["runs_made"] = list(call.runs_made)
    if call.operation in GIVEN_ONCE:
        asked.taken(call.id)
    return said


def _find_run(asked: Asked, call: Started) -> None:
    """Look in history for the call's run, unless it is known. It has none of a call that was
    refused before it ran, nor of an operation it leaves out, and the answer of each has an id all
    the same: so only a run that history has is the call's."""
    if call.run_id is not None:
        return
    try:
        call.run_id = _run_alone(asked, call) if call.alone else _run_of_session(asked, call)
    except HandlerError as exc:  # how the call went is known all the same
        if (issue := Issue.from_error(exc)) not in asked.warnings:
            asked.warnings.append(issue)


def _run_of_session(asked: Asked, call: Started) -> str | None:
    """The run of a call that has a session of its own, as soon as it began."""
    if call.token is None:
        return None
    found = asked.read("runs.list", session=call.token, limit=1)["runs"]
    return found[0]["run_id"] if found else None


def _run_alone(asked: Asked, call: Started) -> str | None:
    """The run of a call made in the level's own session, whose other runs are not the call's: the
    one its answer names, once it ended. One made again names the run it made."""
    if (result := call.result) is None:
        return None
    named = result.report.get("new_run") if call.operation in MADE_AGAIN else result.run_id
    if named is None:
        return None
    try:
        asked.read("runs.show", run_id=named)
    except HandlerError as exc:
        if exc.code != "RUN_NOT_FOUND":
            raise
        return None
    return named


def left(asked: Asked) -> Report:
    """The browser's page goes while the call runs: nobody will ask for its answer."""
    asked.left(asked.path["started_id"])
    return {}


def _so_far(asked: Asked, call: Started) -> Report:
    info = next((i for i in asked.operations() if i.name == call.operation), None)
    if call.run_id is None or info is None or not info.handler.may_be_job:
        return {}
    try:
        report, cut = report_shown(asked.read("runs.show", run_id=call.run_id).get("progress", {}))
    except HandlerError as exc:  # it goes on all the same
        asked.warnings.append(Issue.from_error(exc))
        return {}
    return {"report": report, "cut": cut}


def answer(result: ExecutionResult, fields: Sequence[FieldInfo]) -> Report:
    """A result as its form shows it; `broken`: the rules that rows break, with some of them."""
    own = result.own_report()
    if "verdicts" in own:  # before a cell is cut: a piece of a secret is not known by its shape
        own = {**own, "verdicts": redacted(own["verdicts"])}
    broken, told = broken_of(own)
    report, cut = report_shown(told)
    return {
        "status": result.status,
        "report": report,
        "cut": cut,
        "broken": broken,
        "errors": [error_said(e, fields) for e in result.errors],
    }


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
    Route("POST", "commands/{operation}/start", start, takes=(*STARTS, DRAFT)),
    Route("POST", "commands/{operation}/start/days", days, takes=("params",)),
    Route("GET", "started/{started_id}", started, meanwhile=going),
    Route("POST", "started/{started_id}/left", left, beside=True),
)
