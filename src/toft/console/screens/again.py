"""Screen 28, what is made again: a run (`runs.rerun`), a preset (`runs.preset_run`), and a
run's call as a command to copy.

**One form.** A call made again has the form of its operation (`commands.form_of`), filled in
with what is kept (`runs.kept`), and says what has to be given again and why. The page sends
back only what the person changed or gave, so a value the form can't show as it is stays the
one that was kept. A preset can be saved again while its form is open: the page says which one it
shows (`saved_at`), and another is not run (PRESET_CHANGED). The console runs again only what it
runs at all (`commands.offered`), and asks first what the operation asks first, whatever the page
says.

**No value that was dropped is known here**, so none can be in a form, a command or a preset;
a text that still holds the mark of what was taken out of it is refused on its field."""

from __future__ import annotations

import json
import os
import sys
from collections.abc import Mapping, Sequence
from typing import Any

from toft.api import cell
from toft.cli import spell
from toft.cli.escaped import BATCH
from toft.console.run_script import RUN_SCRIPT, as_typed, toft_here
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.commands import (
    STARTS,
    begun,
    filled_in,
    for_later,
    form_of,
    offered,
    still_asked,
    why_not,
    words_of,
)
from toft.console.screens.days import NONE, settled, shown
from toft.console.screens.fields import choices_of, invalid, kind_of, problem_said
from toft.console.screens.production import weighed
from toft.core.days import TODAY
from toft.core.errors import HandlerError
from toft.core.kept import Why, marks, with_words
from toft.core.params import (
    FieldInfo,
    Problem,
    Wrong,
    date_words_in,
    day_fields,
    describe,
    parse,
    parse_part,
    problems_in,
)
from toft.core.redact import REDACTED
from toft.dispatch import OperationInfo, Returns, asked_first

EMPTY = "''"  # how a form types an empty text
_SCRATCH = (
    " Put its text in the box of the Scratch page, where the last texts that ran stand: it asks "
    "first where the profile is of production."
)
# where a call whose rows no form shows is made, by its operation
ELSEWHERE = {
    "db.fetch_many": _SCRATCH,
    "dataset.fetch_many": _SCRATCH,
    "query.fetch_many": " Run it on its query's page.",
}
BADGES = {  # what stands beside a param to give again; its form says why in full
    Why.SECRET: "secret · not recorded",
    Why.BOUND: "bind values · not recorded",
    Why.COUNTED: "not recorded",
    Why.NAMES: "only its names recorded",
    Why.CHANGED: "a secret was taken out",
    Why.FOLDER: "folder not recorded",
    Why.NEW: "new",
    Why.DAY: "the day of its date words · not recorded",
}

# -- the form of a call that was kept --------------------------------------------------------------


def _kept_run(asked: Asked) -> Report:
    return asked.read("runs.kept", run_id=asked.path["run_id"])


def _kept_preset(asked: Asked) -> Report:
    seen = asked.given.get("saved_at")
    return asked.read("runs.kept", name=asked.path["name"], saved_at=seen)


def _offered(asked: Asked, kept: Report) -> OperationInfo:
    run_id = kept.get("run_id")
    again = f"toft runs rerun {run_id}" if run_id else f"toft runs preset_run {kept['name']}"
    return offered(asked, kept["operation"], again)


def not_here(asked: Asked, run: Report) -> str | None:
    """Why the console never makes the call of `run` again, whatever it is given, and where to;
    None when it may."""
    info = next((info for info in asked.operations() if info.name == run.get("operation")), None)
    if info is None and run.get("module") == "tenant":  # in its tenant's history, and run in none
        return (
            f"{run['operation']} is a tenant command, which no session makes again. Make it anew "
            "on Tenants and settings, or in a terminal: toft tenant --help"
        )
    if info is None or (why := why_not(info)) is None:
        return None
    # rows that only code gives, or a cursor, no terminal has either
    typed = info.returns is Returns.VALUE and info.value_required is None
    there = ELSEWHERE.get(info.name, "")
    if info.name == "dataset.fetch_many" and (run.get("params") or {}).get("table"):
        there = " Read its rows on its table's page, on Lakes."
    if typed:
        there = f" In a terminal: toft runs rerun {run['run_id']}"
    return f"The console does not run {info.name}: {why}.{there}"


def dropped(asked: Asked, run: Report) -> list[Report]:
    """What a call of `run` made again, or a preset, has to be given (`asks_for`); nothing for
    one whose call can't be made again, which is refused when that is asked for."""
    try:
        return asked.read("runs.kept", run_id=run["run_id"], to="copy")["asks_for"]
    except HandlerError:
        return []


def rerun_form(asked: Asked) -> Report:
    return _form(asked, _offered(asked, kept := _kept_run(asked)), kept)


def preset_form(asked: Asked) -> Report:
    return _form(asked, _offered(asked, kept := _kept_preset(asked)), kept)


def _form(asked: Asked, info: OperationInfo, kept: Report) -> Report:
    """The operation's form; `values`: each param that is kept and not its default, as the form
    types it; `again`: those to give again, why, and what is left of each; `added`: those the
    operation has gained since; `wrong`: what is wrong with a value it takes no longer;
    `saved_at`: when the preset it shows was saved."""
    given = [f for f in describe(info.params_cls) if spell.said(f, kept["params"])]
    values = {f.name: typed(f, kept["params"][f.name]) for f in given}
    again = [_again(each) for each in kept["asks_for"]]
    # a text to put right is changed where it stands: a long one is not typed again
    values |= {one["field"]: one["left"] for one in again if one["marked"]}
    form = form_of(asked, info)
    hidden = {one["field"] for one in again if one["why"] == Why.SECRET}
    for field in form["fields"]:  # a block with a secret in it is typed hidden as a whole
        field["secret"] = field["secret"] or field["name"] in hidden
    given = {f.name: f for f in given}
    wrong = [  # what the operation takes may have changed since the call was kept
        problem_said(p, given[p.field], kept["params"][p.field])
        for p in problems_in(info.params_cls, kept["params"])
        if p.field in given
    ]
    made = {"values": values, "again": again, "added": kept["added"], "wrong": wrong}
    return {**form, **made, "saved_at": kept.get("saved_at")}


def _again(each: Mapping[str, Any]) -> Report:
    left, why = each["kept"], each["why"]
    if why == Why.NAMES:
        left = ", ".join(map(str, left)) or None
    text = left if isinstance(left, str) or left is None else cell(left)
    marked = why == Why.CHANGED and isinstance(left, str)
    return {
        "field": each["field"], "why": why, "badge": BADGES[Why(why)],
        "left": text, "marked": marked,
    }  # fmt: skip


def typed(f: FieldInfo, value: Any) -> Any:
    """`value` as a form has it: a text, one for each value of a list, or `yes`. One that no
    text is read back as is shown as JSON: it stays as it is until the field is changed."""
    if isinstance(value, bool) and (choices_of(f) or kind_of(f) == "flag"):
        return "yes" if value else "no"
    try:
        words = spell.words_of(f, value)
    except HandlerError:
        words = [json.dumps(value, ensure_ascii=False)]
    texts = [word or EMPTY for word in words]
    return texts if kind_of(f) in ("list", "pairs") else texts[0]


# -- starting it -----------------------------------------------------------------------------------


def rerun(asked: Action) -> Report:
    kept = _kept_run(asked)
    return _start(asked, kept, "runs.rerun", {"run_id": kept["run_id"]})


def preset_run(asked: Action) -> Report:
    kept = _kept_preset(asked)
    if asked.given.get("saved_at") is None:
        raise invalid("a preset's start needs `saved_at`", "Reload the page.")
    # the call may wait for its turn, and the preset be saved again meanwhile
    of = {"name": kept["name"], "saved_at": kept["saved_at"]}
    return _start(asked, kept, "runs.preset_run", of)


def _start(asked: Action, kept: Report, operation: str, of: Report) -> Report:
    """Start the call again, or say what keeps it from starting, as a form of the operation
    itself does. `params` has what was changed or given; null takes a value back to the
    operation's default."""
    info = _offered(asked, kept)
    cls = info.params_cls
    fields, words, cleared = _filled(asked, info)
    _, _, once = filled_in(asked, info, {})

    typed = _wrongly_typed(info, words)
    problems = [problem_said(p, fields[p.field], words.get(p.field)) for p in typed]
    problems += [_unfilled(each) for each in kept["asks_for"] if each["field"] not in words]
    problems += [_still_marked(name) for name in marks(cls, words, typed=True)]
    if problems:
        return begun(problems=problems)
    changed, whole = _with_kept(info, kept, words, cleared)
    if taken := _words_taken_out(kept, changed):
        return begun(problems=taken)
    # what the operation takes may have changed since the call was kept
    if wrong := problems_in(cls, whole):
        return begun(problems=[problem_said(p, fields[p.field], None) for p in wrong])
    day, instead = settled(asked, info, whole, typed=False)
    if instead is not None:
        return begun(**instead)
    changed, whole = changed | day, whole | day
    made = weighed(asked, info, whole)
    asks = asked_first(info, parse(cls, made.params))
    if left := still_asked(info, made.asks(asks), asked.given.get("confirmed")):
        return begun(asks=left)
    # a run is made again only where it was made, which is here
    environment = None if operation == "runs.rerun" else made.environment
    changed |= {name: value for name, value in made.params.items() if value != whole[name]}
    call = {**of, "params": changed, "confirm": bool(asks)}
    alone = info.needs_level_alone
    return begun(started=asked.start(operation, call, once, environment, alone=alone).id)


def _filled(
    asked: Asked, info: OperationInfo
) -> tuple[dict[str, FieldInfo], dict[str, Any], list[str]]:
    """The operation's fields, the words of those a page changed, and those it cleared (null)."""
    given = asked.given.get("params", {})
    if not isinstance(given, dict):
        raise invalid("a start needs `params` and `once`", "Reload the page.")
    cleared = [name for name, value in given.items() if value is None]
    fields, words = words_of(info, {n: value for n, value in given.items() if value is not None})
    if not set(cleared) <= fields.keys():
        raise invalid("the form has a param the operation does not take", "Reload the page.")
    return fields, words, cleared


def _wrongly_typed(info: OperationInfo, words: Mapping[str, Any]) -> list[Problem]:
    found = problems_in(info.params_cls, words, from_cli=True)
    return [p for p in found if p.kind is not Wrong.MISSING]


def _with_kept(
    info: OperationInfo, kept: Report, words: Mapping[str, Any], cleared: Sequence[str]
) -> tuple[dict[str, Any], dict[str, Any]]:
    """What is changed in the call, and the whole call: with what was kept of it, and with the date
    words that were kept beside a value given now, as the call itself has them (`with_words`)."""
    cls, fields = info.params_cls, {f.name: f for f in describe(info.params_cls)}
    part = parse_part(cls, words, fields, from_cli=True)
    changed = {name: getattr(part, name) for name in words}
    changed |= {n: fields[n].default for n in cleared if not fields[n].required}
    whole = {**kept["params"], **with_words(info.params_cls, _held(kept), changed)}
    for name in cleared:
        if fields[name].required:
            whole.pop(name, None)
    return changed, whole


def _held(kept: Report) -> Report:
    """All that is left of the call's params (`toft.core.kept.Kept.held`)."""
    return {each["field"]: each["kept"] for each in kept["asks_for"]} | kept["params"]


def _words_taken_out(kept: Report, changed: Mapping[str, Any]) -> list[Report]:
    """A problem for each param that was filled in with a date word which is gone from it now: the
    call would have it all the same, so the form can't say that it has not."""
    problems = []
    for name, value in changed.items():
        words = date_words_in(kept["params"].get(name))
        if gone := [f"`{one}`" for one in words if one not in (value or {})]:
            hint = "Give each a date word or a day here, or make a new call without it."
            message = f"The call was given a date word for {', '.join(gone)}, and has it still"
            problems.append({"field": name, "message": message, "hint": hint})
    return problems


def _days(asked: Asked, kept: Report) -> Report:
    """What the date words of the call are, as the form has it now: nothing while the day that they
    count from has to be given still, as what they are now is a guess."""
    info = _offered(asked, kept)
    _, words, cleared = _filled(asked, info)
    if _wrongly_typed(info, words):  # it is being typed
        words, cleared = {}, []
    if any(each["why"] == Why.DAY and each["field"] not in words for each in kept["asks_for"]):
        return dict(NONE)
    whole = _with_kept(info, kept, words, cleared)[1]
    # of what has to be given again the call has the words, whatever is given beside them
    left = {name: words for name, held in _held(kept).items() if (words := date_words_in(held))}
    return shown(asked, info, left | whole, typed=False)


def rerun_days(asked: Asked) -> Report:
    return _days(asked, _kept_run(asked))


def preset_days(asked: Asked) -> Report:
    return _days(asked, _kept_preset(asked))


def _unfilled(each: Mapping[str, Any]) -> Report:
    hint = "The day the run was made on, such as 2026-12-24." if each["why"] == Why.DAY else None
    return {"field": each["field"], "message": f"Give it again: {each['why']}", "hint": hint}


def _still_marked(name: str) -> Report:
    return {
        "field": name,
        "message": "It still holds the mark of what run history took out",
        "hint": "Type what stood there in its place.",
    }


# -- presets ---------------------------------------------------------------------------------------


def presets(asked: Asked) -> Report:
    return asked.read("runs.presets")


def preset(asked: Asked) -> Report:
    return asked.read("runs.preset_show", name=asked.path["name"])


def save(asked: Action) -> Report:
    """Keep a call as a preset: a run's, or the one a form holds (`operation`, `params`). What
    history dropped is not here to be saved: the preset asks for it each time. A form with
    something wrong in it saves nothing, and gets its `problems`. A name that is taken is refused,
    unless the page `replace`s it."""
    run_id, operation = asked.given.get("run_id"), asked.given.get("operation")
    if (run_id is None) == (operation is None):
        raise invalid("a preset is saved from a run or a form", "Reload the page.")
    if operation is not None:
        info = offered(asked, str(operation))
        params, problems = for_later(info, asked.given.get("params", {}))
        if problems:
            return {"problems": problems}
    else:
        kept = asked.read("runs.kept", run_id=run_id, to="save")
        record = asked.read("runs.show", run_id=kept["run_id"])["params"]
        again = {each["field"]: record.get(each["field"], REDACTED) for each in kept["asks_for"]}
        operation, params = kept["operation"], {**kept["params"], **again}
    return asked.do(
        "runs.preset_save",
        from_cli=False,  # a name is what was typed, `none` too
        name=asked.given.get("name"),
        operation=operation,
        params=params,
        description=asked.given.get("description"),
        if_exists="overwrite" if asked.given.get("replace") is True else "fail",
    )


# -- a call as a command ---------------------------------------------------------------------------


def started_by() -> tuple[str, str]:
    """What starts a toft command that is copied, to be pasted in bash or PowerShell: as
    `toft_here`, but with the slashes both take; and the characters that way of starting it
    would change in a word (`toft.cli.escaped`): run.bat hands every word through cmd."""
    script = os.environ.get(RUN_SCRIPT)
    if not script:
        return "toft", ""
    if sys.platform != "win32":
        return toft_here(), ""
    start = as_typed(script.replace("\\", "/"))
    if not script.lower().endswith((".bat", ".cmd")):
        return f"{start} --", ""
    # cmd, started by Git Bash, takes a path in quotes only when no other word has any
    return f"{start} --", BATCH + (" " if '"' in start else "")


def command(asked: Asked) -> Report:
    """The `toft` command that makes a run's call, for bash and PowerShell alike, each param
    that was dropped a placeholder (`lacks`). `folder`: it works in the folder the console was
    started in, as the script that started it does."""
    kept = asked.read("runs.kept", run_id=asked.path["run_id"], to="copy")
    info = next(info for info in asked.operations() if info.name == kept["operation"])
    return _command(info, kept, kept["at"], kept["environment"])


def form_command(asked: Asked) -> Report:
    """The command that makes the call a form holds, as `command` gives a run's; or what is
    wrong in the form (`problems`). It is asked for by a POST, so that nothing that was typed is
    in an address, and makes no run."""
    info = offered(asked, asked.path["operation"])
    params, problems = for_later(info, asked.given.get("params", {}))
    if problems:
        return {"problems": problems}
    kept = asked.read("runs.kept", operation=info.name, params=params, to="copy")
    environment = weighed(asked, info, params).environment or asked.environment
    return _command(info, kept, asked.level, environment)


def _command(info: OperationInfo, kept: Report, at: str, environment: str | None) -> Report:
    lacks = [each["field"] for each in kept["asks_for"]]
    words = {each["field"]: date_words_in(each["kept"]) for each in kept["asks_for"]}
    params = {**kept["params"], **{name: found for name, found in words.items() if found}}
    for day in day_fields(info.params_cls).values():
        if params.get(day) == TODAY:  # as it is when nothing says so
            del params[day]
    start, hard = started_by()
    line = spell.command(info, params, lacks, tenant=at, environment=environment, hard=hard)
    return {"command": f"{start} {line}", "lacks": lacks, "folder": start != "toft"}


ROUTES = (
    Route("GET", "runs/{run_id}/rerun", rerun_form),
    Route("POST", "runs/{run_id}/rerun", rerun, takes=STARTS),
    Route("POST", "runs/{run_id}/rerun/days", rerun_days, takes=("params",)),
    Route("GET", "runs/{run_id}/command", command),
    Route("POST", "commands/{operation}/command", form_command, takes=("params",)),
    Route("GET", "presets", presets),
    Route(
        "POST",
        "presets",
        save,
        takes=("name", "description", "run_id", "operation", "params", "replace"),
    ),
    Route("GET", "presets/{name}", preset),
    Route("GET", "presets/{name}/run", preset_form),
    Route("POST", "presets/{name}/run", preset_run, takes=(*STARTS, "saved_at")),
    Route("POST", "presets/{name}/run/days", preset_days, takes=("params", "saved_at")),
)
