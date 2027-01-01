"""Screen 30, Vault: the profiles of a level, one profile, and what is done with one: added,
changed, archived, tested, and its secret copied without showing it.

**A secret comes in, and never goes out.** The page sends one that was typed with the add or the
change it is for, and no answer here holds one: `vault.copy` puts it on the clipboard of the
machine the console runs on, which is the one its reader sits at, and says so. No read here asks
the OS keyring anything (`toft.vault.overview`).

A test is started as every command is (`commands/vault.test/start`), so one of a production profile
asks first and runs in a session of its own, opened in production. An archived profile is reached by
its id, since its name may be another one's now."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Any

from toft.cli import spell
from toft.console.screens.again import started_by
from toft.console.screens.base import Action, Asked, Report, Route
from toft.console.screens.fields import invalid
from toft.core.ages import time_of
from toft.core.errors import ErrorCategory, HandlerError, with_names

RUNS = 5  # a profile's page shows
LOOKED_AT = 200  # runs whose params hold the name: another profile's name may begin with it
MODULE = "vault."
PROFILE = "vault/profile/{profile}"


# -- the profiles ----------------------------------------------------------------------------------


def profiles(asked: Asked) -> Report:
    """Every profile of the level, the archived ones too."""
    return asked.read("vault.overview")


def count(asked: Asked) -> Report:
    """How many profiles the level has: all that Global shows of them."""
    found = asked.read("vault.list")["profiles"]
    asked.warnings.clear()  # they may name one
    return {"profiles": len(found)}


def forms(asked: Asked) -> Report:
    """What the add and edit forms ask for on each platform."""
    return asked.read("vault.forms")


# -- one profile -----------------------------------------------------------------------------------


def profile(asked: Asked) -> Report:
    """One profile: what the list says of it, why its last test failed, what names it, and the
    newest of its own runs."""
    every = asked.read("vault.overview")["profiles"]
    one = _found(every, asked.path["profile"])
    named = asked.read("vault.named_by", name=one["name"])
    return {
        "profile": one,
        "error": _why_failed(asked, one["last_test"]),
        "named": named["named"],
        "total": named["total"],
        "runs": _runs(asked, one, every),
    }


def _found(every: Sequence[Report], wanted: str) -> Report:
    """The active profile of that name, in any case, or the one with that id, its own or its
    artifact's: an archived one has no name any more."""
    active = [one for one in every if one["archived_at"] is None]
    for one in active:
        if one["name"].lower() == wanted.lower():
            return one
    for one in every:
        if wanted in (one["id"], one["artifact_id"]):
            return one
    names = [one["name"] for one in active]
    raise HandlerError(
        ErrorCategory.NOT_FOUND,
        "PROFILE_NOT_FOUND",
        "the level has no profile of that name",
        with_names("", wanted, names, "Profiles") if names else "It has none yet: add one.",
    )


def _why_failed(asked: Asked, test: Mapping[str, Any] | None) -> Report | None:
    """The first error of a test that failed, in its own words, as its run keeps them."""
    if test is None or test["code"] is None:
        return None
    result = asked.read("runs.show", run_id=test["run_id"])["result"] or {}
    return next(iter(result.get("errors") or ()), None)


def _runs(asked: Asked, one: Report, every: Sequence[Report]) -> list[Report]:
    """The newest runs of the vault about the profile: those of one that had its name before, or
    has had it since, are not its own."""
    name = one["name"].lower()
    ended = [other["archived_at"] for other in every if other["name"].lower() == name]
    since = max((at for at in ended if at and at < time_of(one["created_at"])), default="")
    until = one["archived_at"]
    listed = asked.read("runs.list", operation=MODULE, find=one["name"], wide=True, limit=LOOKED_AT)
    return [
        {key: run[key] for key in ("run_id", "operation", "status", "started_at", "opened_by")}
        for run in listed["runs"]
        if (run["about"] or "").lower() == name
        and since < run["started_at"]
        and (until is None or run["started_at"] <= until)  # its archive may take no millisecond
    ][:RUNS]


# -- what is done with one -------------------------------------------------------------------------


def add(asked: Action) -> Report:
    given = {key: _text(asked, key) for key in ("name", "platform")}
    if tag := _text(asked, "tag"):
        given["tag"] = tag
    return _done(asked, asked.do("vault.add", **given, **_both_give(asked)))


def edit(asked: Action) -> Report:
    """Change what is given, and nothing else. An empty tag takes away the one there is."""
    tag = {} if asked.given.get("tag") is None else {"tag": _text(asked, "tag")}
    return _done(asked, asked.do("vault.edit", name=_name(asked), **tag, **_both_give(asked)))


def _both_give(asked: Asked) -> Report:
    """What the add and the edit form may both give: a classification or a secret that is empty
    was not given, so a profile keeps the one it has."""
    found = {key: text for key in ("classification", "secret") if (text := _text(asked, key))}
    words = _settings(asked)
    return {**found, **({"settings": words} if words else {})}


def _settings(asked: Asked) -> list[str]:
    """The settings a form gives, as `--settings KEY=VALUE` words: so a port is a number here too,
    and null takes one away."""
    settings = asked.given.get("settings") or {}
    if not isinstance(settings, dict) or not all(
        value is None or isinstance(value, str) for value in settings.values()
    ):
        raise invalid("`settings` are no texts by name", "Reload the page.")
    return [f"{name}={'null' if value is None else value}" for name, value in settings.items()]


def command(asked: Asked) -> Report:
    """The `toft` command that adds the profile a form describes, or changes the one it `edits`,
    for bash and PowerShell alike: a name or a platform that is not given yet is a placeholder.
    The page says only that there is a secret (`has_secret`): the command asks for it, typed
    hidden."""
    name = "vault.edit" if asked.given.get("edits") is True else "vault.add"
    info = next(info for info in asked.operations() if info.name == name)
    needs = ("name",) if name == "vault.edit" else ("name", "platform")
    given = {key: text for key in (*needs, "tag", "classification") if (text := _text(asked, key))}
    if name == "vault.edit" and asked.given.get("tag") == "":
        given["tag"] = ""
    if words := _settings(asked):  # one that is a credential goes on no command line
        given["settings"] = asked.read("vault.check_settings", settings=words)["settings"]
    if asked.given.get("has_secret") is True:
        given["secret"] = "-"
    lacks = [key for key in needs if key not in given]
    start, hard = started_by()
    line = spell.command(info, given, lacks, tenant=asked.level, hard=hard)
    return {"command": f"{start} {line}", "lacks": lacks, "folder": start != "toft"}


def _text(asked: Asked, name: str) -> str:
    found = asked.given.get(name)
    if found is None:
        return ""
    if not isinstance(found, str):  # never what it is: a secret may be in the wrong place
        raise invalid(f"`{name}` is no text", "Reload the page.")
    return found


def archive(asked: Action) -> Report:
    """Archive the profile that the page shows, by its id too: one that is out of date may show a
    profile whose name is another one's by now."""
    which = {"name": _name(asked), "id": _text(asked, "id")}
    return _done(asked, asked.do("vault.archive", from_cli=False, **which))


def _name(asked: Asked) -> str:
    return asked.path["profile"]


def _done(asked: Action, report: Report) -> Report:
    """The change's own report, without the values of the settings, and the run that made it."""
    kept = {key: report[key] for key in ("name", "id", "changed", "has_secret") if key in report}
    return {**kept, "run_id": asked.run_id}


# -- the secret, copied ----------------------------------------------------------------------------


def copy(asked: Action) -> Report:
    """Put the profile's secret on this machine's clipboard. The answer is that it is there."""
    said = asked.do("vault.copy", from_cli=False, profile=_name(asked))
    kept = {key: said[key] for key in ("profile", "copy", "clears_in_s")}
    return {**kept, "run_id": asked.run_id}


def copied(asked: Asked) -> Report:
    """What became of the last secret this level copied: whether it is still on the clipboard."""
    return asked.read("vault.copied")


_FORM = ("tag", "classification", "settings", "secret")
ROUTES: Sequence[Route] = (
    # apart: a test or an add that the level makes holds none of them back
    Route("GET", "vault", profiles, apart=True),
    Route("GET", "vault/count", count, opens=False),
    Route("GET", "vault/forms", forms, apart=True),
    Route("GET", "vault/copied", copied, apart=True),
    Route("POST", "vault", add, takes=("name", "platform", *_FORM)),
    Route(
        "POST", "vault/command", command, takes=("name", "platform", "edits", "has_secret", *_FORM)
    ),
    Route("GET", PROFILE, profile, apart=True),
    Route("POST", f"{PROFILE}/edit", edit, takes=_FORM),
    Route("POST", f"{PROFILE}/archive", archive, takes=("id",)),
    Route("POST", f"{PROFILE}/copy", copy),
)
