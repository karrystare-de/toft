"""Screen 24, Projects: a level's projects with how the last lint and test of each went, and one:
its Python and packages, git, README, tasks, the secrets it asks for by name, and its files.

Looking records no run, runs none of a project's code and asks the network nothing: which packages
are outdated is what `storage.outdated` said when somebody last asked it. Git is asked `apart` from
the rest, as a slow one would hold back the list.

What a button does is an operation's own call (`commands/OPERATION/start`), whose run and log the
page follows; `runs/about` finds those that another page started. The form of a new project is made
of `storage.create`'s `ProjectConfig`, and starts that."""

from __future__ import annotations

from typing import Any

from toft.console.screens.base import MOST, Asked, Report, Route
from toft.console.screens.commands import form_of, offered
from toft.console.screens.fields import fields_of
from toft.contracts import Issue
from toft.core.config import Config, union_members
from toft.core.errors import HandlerError
from toft.core.params import describe

CREATE = "storage.create"
ASKED_FIRST = ("scope", "kind", "python", "classification", "purpose")


def projects(asked: Asked) -> Report:
    """Every project of the level, with the stage of its artifact."""
    found = asked.read("storage.projects")["projects"]
    stages = _stages(asked) if found else {}
    rows = [{**row, "stage": stages.get(row["id"])} for row in found[:MOST]]
    return {"projects": rows, "more": max(0, len(found) - MOST)}


def _stages(asked: Asked) -> dict[str, str | None]:
    """The stage of each project's artifact, by its id; none, with a warning, when the artifacts
    can't be read: the projects show all the same."""
    try:
        # an archived one too: archiving moves the stage
        found = asked.read("artifacts.find", type="project", status="all", limit=MOST)["artifacts"]
    except HandlerError as exc:
        asked.warnings.append(Issue.from_error(exc))
        return {}
    return {one["id"]: one["stage"] for one in found}


def git(asked: Asked) -> Report:
    """The branch of each project and how many files are changed, which git says."""
    return asked.read("storage.projects_git")


def count(asked: Asked) -> Report:
    """How many projects the level has, and of how many the last tests failed: all that Global
    shows of them."""
    found = asked.read("storage.projects", brief=True)["projects"]
    asked.warnings.clear()  # they may name a project
    tests = [row["last"]["test"] for row in found]
    return {
        "projects": len(found),
        "failing": sum(1 for t in tests if t and not t["passed"]),
    }


def form(asked: Asked) -> Report:
    """The form of a new project: its name, and every field of `ProjectConfig`."""
    info = offered(asked, CREATE)
    fields = {f.name: f for f in describe(info.params_cls)}
    config: Any = next(
        one for one in union_members(fields["project"].type)
        if isinstance(one, type) and issubclass(one, Config)
    )  # fmt: skip
    first = {name: at for at, name in enumerate(ASKED_FIRST)}
    asks = sorted([fields["scope"], *describe(config)], key=lambda f: first.get(f.name, len(first)))
    # what a dry run of `storage.create` says, that the name is free, the call itself says too
    return {**form_of(asked, info), "dry_run": False, "fields": fields_of(asks, asked.modules)}


def place(asked: Asked) -> Report:
    """What is at the place of a new project, before it is made."""
    return asked.read("storage.project_place", **asked.given)


def project(asked: Asked) -> Report:
    return asked.read("storage.project_look", scope=asked.path["scope"])


def files(asked: Asked) -> Report:
    """What is in a folder of the project, but for what git ignores: its first `limit` entries."""
    return asked.read("storage.project_files", scope=asked.path["scope"], **asked.given)


PROJECT = "projects/project/{scope}"
ROUTES = (
    Route("GET", "projects", projects, apart=True),
    Route("GET", "projects/git", git, apart=True),
    Route("GET", "projects/count", count, apart=True),
    Route("GET", "projects/form", form),
    Route("GET", "projects/place", place, takes=("scope",)),
    Route("GET", PROJECT, project, apart=True),
    Route("GET", f"{PROJECT}/files", files, takes=("dir", "limit"), apart=True),
)
