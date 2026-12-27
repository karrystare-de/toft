"""Each notebook kept in the tenant's notebooks folder is an artifact of type `notebook`, named
by its path in the folder (`q3/orders.ipynb`). JupyterLab and VS Code make, rename and delete
the files, never toft, so the module brings its artifacts in step whenever it runs a change
(`notebook.start`, `stop` and `open`): a new notebook is registered, one gone is archived
because it went, one back is made active again, the same artifact with its tags and links,
and one renamed in case only (`two.ipynb` to `Two.ipynb`) is renamed. One a person archived
stays archived. A notebook renamed otherwise is one gone and one new.

A step that fails is a warning, as storage's are for a scope's artifact: the start or stop
it serves goes on, and the next one tries again. So is an entry storage refuses to serve (a
link out of the folder, a name written decomposed): it is left out. A name that looks like a
secret is never repeated in a warning (SECRET_IN_TEXT)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from toft.contracts import Issue
from toft.core.errors import HandlerError
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import HandlerContext

TYPE = "notebook"
SUFFIX = ".ipynb"
GONE = "gone"  # why the module archives a notebook's artifact: its file went
FOUND_AT_MOST = 1_000_000  # find's limit: every notebook artifact the tenant has
RETRY = "It is tried again at the next toft notebook start, stop or open."

type Artifact = dict[str, Any]  # an artifact as `artifacts.find` lists it
type Change = Callable[[HandlerContext, str], None]  # a change to the artifact with that id


@dataclass
class Synced:
    """What a sync did, by notebook name, and the artifact ids it touched."""

    registered: list[str] = field(default_factory=list)
    back: list[str] = field(default_factory=list)
    renamed: list[str] = field(default_factory=list)
    archived: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    def report(self) -> dict[str, list[str]]:
        """The lists that hold something, for the call's report."""
        done = {
            "registered": self.registered,
            "back": self.back,
            "renamed": self.renamed,
            "archived": self.archived,
        }
        return {key: names for key, names in done.items() if names}


@dataclass(frozen=True)
class Step:
    """A change to one notebook's artifact, and the list that notes it once done."""

    name: str  # the notebook's name, for the report
    artifact_id: str
    change: Change
    into: list[str]


def notebooks(folder: ScopedPath, prefix: str = "") -> tuple[list[str], list[Issue]]:
    """The notebooks under `folder`, by path in it, sorted, and a warning for each entry
    storage refuses to serve, which is left out. Hidden entries are left out too:
    JupyterLab's `.ipynb_checkpoints`, VS Code's `.vscode`, and the like."""
    found: list[str] = []
    refused: list[Issue] = []
    for entry in folder.iterdir():
        name = entry.name
        if name.startswith("."):
            continue
        try:
            if entry.is_dir():
                more, worse = notebooks(entry, f"{prefix}{name}/")
                found += more
                refused += worse
            elif is_notebook(name) and entry.is_file():
                found.append(prefix + name)
        except HandlerError as exc:  # a link out of the folder, a name toft can't serve
            message = f"{prefix}{name}: left out of the notebooks: {exc.message}"
            refused.append(Issue(exc.code, message, exc.hint))
    return sorted(found), refused


def is_notebook(path: str) -> bool:
    """Whether a path in the folder is a notebook's, by its name: `orders.ipynb`."""
    name = path.rpartition("/")[2]
    return name.casefold().endswith(SUFFIX) and not name.startswith(".")


def key(name: str) -> str:
    return name.casefold()


def sync(context: HandlerContext, folder: ScopedPath) -> Synced:
    """Bring the tenant's notebook artifacts in step with the notebooks in `folder`."""
    done = Synced()
    names, done.warnings = notebooks(folder)
    on_disk = {key(name): name for name in names}
    known: dict[str, list[Artifact]] = {}
    found = context.dispatch("artifacts.find", type=TYPE, status="all", limit=FOUND_AT_MOST)
    for artifact in found.report["artifacts"]:  # the newest change first
        known.setdefault(key(artifact["name"]), []).append(artifact)
    for k, name in on_disk.items():
        _keep(context, name, known.get(k, []), done)
    for k, held in known.items():
        for a in held:
            if k not in on_disk and a["status"] == "active":
                _step(context, done, Step(a["name"], a["id"], _archive, done.archived))
    return done


def keep(context: HandlerContext, name: str) -> Synced:
    """Bring the artifact of one notebook in step, which was just written: it is there, so what
    fails here is a warning each time, and never the call's end."""
    done = Synced()
    try:
        found = context.dispatch(
            "artifacts.find", type=TYPE, name=name, exact=True, status="all", limit=FOUND_AT_MOST
        )
        _keep(context, name, found.report["artifacts"], done)
    except HandlerError as exc:
        done.warnings.append(_warning("ARTIFACT_STALE", "was not brought in step", name, exc))
    return done


def _keep(context: HandlerContext, name: str, held: list[Artifact], done: Synced) -> None:
    """Notebook `name` is in the folder: register it, rename its artifact when its case
    changed, or make it active again if it was archived because it went. One superseded, or
    archived by a person, stays."""
    live = [a for a in held if a["status"] != "archived"]
    if live:
        if live[0]["status"] == "active" and live[0]["name"] != name:
            _step(context, done, Step(name, live[0]["id"], _renamed_to(name), done.renamed))
        return
    for artifact in held:
        got = context.dispatch("artifacts.get", id=artifact["id"]).report
        if got.get("archived_because") == GONE:
            _step(context, done, Step(name, artifact["id"], _activate, done.back))
            return
    if held:
        return  # a person archived it
    try:
        made = context.dispatch("artifacts.register", type=TYPE, name=name).report
    except HandlerError as exc:
        done.warnings.append(_warning("ARTIFACT_MISSING", "was not registered", name, exc))
        return
    done.registered.append(name)
    done.ids.append(made["id"])


def _archive(context: HandlerContext, artifact_id: str) -> None:
    context.dispatch("artifacts.set_status", id=artifact_id, status="archived", because=GONE)


def _activate(context: HandlerContext, artifact_id: str) -> None:
    context.dispatch("artifacts.set_status", id=artifact_id, status="active")


def _renamed_to(name: str) -> Change:
    def rename(context: HandlerContext, artifact_id: str) -> None:
        context.dispatch("artifacts.rename", id=artifact_id, name=name)

    return rename


def _step(context: HandlerContext, done: Synced, step: Step) -> None:
    try:
        step.change(context, step.artifact_id)
    except HandlerError as exc:
        issue = _warning("ARTIFACT_STALE", "was not brought in step", step.name, exc)
        done.warnings.append(issue)
        return
    step.into.append(step.name)
    done.ids.append(step.artifact_id)


def _warning(code: str, what: str, name: str, exc: HandlerError) -> Issue:
    shown = "a notebook whose name looks like a secret" if exc.code == "SECRET_IN_TEXT" else name
    return Issue(code, f"{shown}: its artifact {what} ({exc.code})", f"{exc.hint} {RETRY}")
