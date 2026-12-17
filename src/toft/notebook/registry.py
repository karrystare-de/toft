"""Each notebook kept in the tenant's notebooks folder is an artifact of type `notebook`, named
by its path in the folder (`q3/orders.ipynb`). JupyterLab and VS Code make, rename and delete
the files, never toft, so the module brings its artifacts in step whenever it runs a change
(`notebook.start`, `stop` and `open`): a new notebook is registered, one gone is archived
because it went, and one back is made active again, the same artifact with its tags and
links. One a person archived stays archived. A renamed notebook is one gone and one new.

A step that fails is a warning, as storage's are for a scope's artifact: the start or stop
it serves goes on, and the next one tries again. A name that looks like a secret is never
repeated in a warning (SECRET_IN_TEXT)."""

from __future__ import annotations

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


@dataclass
class Synced:
    """What a sync did, by notebook name, and the artifact ids it touched."""

    registered: list[str] = field(default_factory=list)
    back: list[str] = field(default_factory=list)
    archived: list[str] = field(default_factory=list)
    ids: list[str] = field(default_factory=list)
    warnings: list[Issue] = field(default_factory=list)

    def report(self) -> dict[str, list[str]]:
        """The lists that hold something, for the call's report."""
        done = {"registered": self.registered, "back": self.back, "archived": self.archived}
        return {key: names for key, names in done.items() if names}


def notebooks(folder: ScopedPath, refused: list[Issue], prefix: str = "") -> list[str]:
    """The notebooks under `folder`, by path in it, sorted. Hidden entries are left out:
    JupyterLab's `.ipynb_checkpoints`, VS Code's `.vscode`, and the like. An entry storage
    refuses (a link out of the scope) is left out too, with a warning in `refused`."""
    found: list[str] = []
    for entry in folder.iterdir():
        name = entry.name
        if name.startswith(".") or getattr(entry, "note", None):
            continue  # hidden, or a name toft can't serve
        try:
            if entry.is_dir():
                found += notebooks(entry, refused, f"{prefix}{name}/")
            elif name.casefold().endswith(SUFFIX) and entry.is_file():
                found.append(prefix + name)
        except HandlerError as exc:
            refused.append(
                Issue(
                    exc.code,
                    f"{prefix}{name}: not looked in for notebooks: {exc.message}",
                    exc.hint,
                )
            )
    return sorted(found)


def key(name: str) -> str:
    return name.casefold()


def sync(context: HandlerContext, folder: ScopedPath) -> Synced:
    """Bring the tenant's notebook artifacts in step with the notebooks in `folder`."""
    done = Synced()
    on_disk = {key(name): name for name in notebooks(folder, done.warnings)}
    known: dict[str, list[dict[str, Any]]] = {}
    found = context.dispatch("artifacts.find", type=TYPE, status="all", limit=FOUND_AT_MOST)
    for artifact in found.report["artifacts"]:  # the newest change first
        known.setdefault(key(artifact["name"]), []).append(artifact)
    for k, name in on_disk.items():
        _keep(context, name, known.get(k, []), done)
    for k, held in known.items():
        for artifact in held:
            if k not in on_disk and artifact["status"] == "active":
                _step(context, done, done.archived, artifact["name"], artifact["id"], _archive)
    return done


def _keep(context: HandlerContext, name: str, held: list[dict[str, Any]], done: Synced) -> None:
    """Notebook `name` is in the folder: register it, or make its artifact active again if it
    was archived because it went. One active or superseded, or archived by a person, stays."""
    if any(a["status"] != "archived" for a in held):
        return
    for artifact in held:
        got = context.dispatch("artifacts.get", id=artifact["id"]).report
        if got.get("archived_because") == GONE:
            _step(context, done, done.back, name, artifact["id"], _activate)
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


def _step(
    context: HandlerContext,
    done: Synced,
    into: list[str],
    name: str,
    artifact_id: str,
    change: Any,
) -> None:
    try:
        change(context, artifact_id)
    except HandlerError as exc:
        done.warnings.append(_warning("ARTIFACT_STALE", "was not brought in step", name, exc))
        return
    into.append(name)
    done.ids.append(artifact_id)


def _warning(code: str, what: str, name: str, exc: HandlerError) -> Issue:
    shown = "a notebook whose name looks like a secret" if exc.code == "SECRET_IN_TEXT" else name
    return Issue(code, f"{shown}: its artifact {what} ({exc.code})", f"{exc.hint} {RETRY}")
