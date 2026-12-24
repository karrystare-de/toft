"""A project's context package (ADR 0003): read-only copies of the designs, documents and decisions
that are linked to it, and its open tasks, in its git-ignored `.toft/docs/`, for the coding agents
that work in it and can reach nothing of toft.

    .toft/docs/README.md             what there is, and what was left out
    .toft/docs/designs/<title>.md    and decisions/ and documents/
    .toft/docs/tasks.md              the open tasks, each with its description

**What is copied** is what a link says belongs to the project, whichever way it leads: `implements`
to its design, `part_of` from a task. A text that only mentions the project is no such link. The
texts come from `docs` and `work` through child dispatch, as their pages show them (a draft too),
and what looks like a secret in one is hidden (`toft.core.redact`).

**toft never reads them back.** Asked again it writes every file anew and takes away those of what
is linked no more. It knows its own files by their first line (`template.context_head`), and leaves
any other file alone. Each file is marked read-only, so that an editor says so before somebody
types into a copy. It is no lock: the owner, and an agent, may take the mark off."""

from __future__ import annotations

import os
import stat
from collections import Counter
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from toft.contracts import Issue
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import kebab
from toft.core.personal import own_part, personal_part
from toft.core.redact import redact
from toft.core.scoped_paths import ScopedPath
from toft.dispatch import HandlerContext, Outcome, Request
from toft.storage import scopes, temp_folders
from toft.storage.catalog import ScopeRow
from toft.storage.projects import ProjectHandler, ScopeParams
from toft.storage.template import CONTEXT_FOLDER, CONTEXT_MARK, context_head

INDEX, TASKS = "README.md", "tasks.md"
DESIGNS, DECISIONS, DOCUMENTS = "designs", "decisions", "documents"
FOLDERS = {"design": DESIGNS, "decision": DECISIONS}  # by the document's kind; any other: DOCUMENTS
MOST_DOCUMENTS, MOST_TASKS = 200, 500  # an agent reads no more, and nobody links more by hand
MOST_BYTES = 20_000_000  # of all the documents together
WAIT_S = 10.0  # for another call that writes the same project's
LOCK = "context.lock"
MENTIONS = "mentions"
CLOSED = ("done", "dropped")
READ_ONLY = stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH


@dataclass(frozen=True, kw_only=True)
class ContextParams(ScopeParams):
    dry_run: bool = field(
        default=False, metadata={"help": "List the files it would write, and write none."}
    )


@dataclass(frozen=True)
class Copy:
    """One file of the package."""

    path: str
    title: str
    text: str
    line: str  # what the index says of it
    hidden: bool = False  # whether something in it looked like a secret


@dataclass
class Package:
    """What a project's package holds, before anything is written."""

    documents: list[Copy] = field(default_factory=list)
    tasks: Copy | None = None
    open_tasks: int = 0
    others: list[str] = field(default_factory=list)  # what else is linked, a line of the index each
    left_out: list[str] = field(default_factory=list)  # and what is not copied, with why
    cut: int = 0  # of those, how many were too many, too large or not to be read
    mentions: int = 0


class Context(ProjectHandler):
    """Write a project's context package: read-only copies of its designs, documents and open tasks.

    They are for the coding agents that work in the project, in its git-ignored .toft/docs/. What is
    copied is what is linked to the project (toft artifacts link). Run it again to refresh them:
    toft never reads them back, so an edit there is lost."""

    name = "storage.context"
    params_cls = ContextParams
    history_keys = ("name", "documents", "tasks", "removed", "dry_run")
    tables = {"files": {"path": str, "title": str}}

    def on_handle(self, request: Request[ContextParams]) -> Outcome:
        p = request.params
        row = self.project(p.scope)
        with self.alone(row):
            top = scopes.scoped(self.tenant, row, CONTEXT_FOLDER, writable=True)
            there = Place(top)
            package = gather(self.context, row, there.others)
            files = [*package.documents, *([package.tasks] if package.tasks else [])]
            files.append(Copy(INDEX, f"The context package of {row.name}", index(row, package), ""))
            report: dict[str, Any] = {
                "name": row.name,
                "folder": CONTEXT_FOLDER,
                "documents": len(package.documents),
                "tasks": package.open_tasks,
                "left_out": len(package.left_out),
                "removed": len(there.own - {one.path for one in files} - {INDEX}),
                "files": [
                    {"path": f"{CONTEXT_FOLDER}/{one.path}", "title": one.title}
                    for one in sorted(files, key=lambda one: one.path)
                ],
                "dry_run": p.dry_run,
            }
            if not p.dry_run:
                self.write(row, there, files)
        warnings = tuple(self.warnings(row, there, package))
        return Outcome(report=report, warnings=warnings, artifacts=(row.id,))

    @contextmanager
    def alone(self, row: ScopeRow) -> Iterator[None]:
        """While nobody else writes this project's package; CONTEXT_RUNNING when somebody does."""
        lock = temp_folders.made(self.tenant, temp_folders.PROJECTS, row.id) / LOCK
        held = locks.wait_for(lambda: locks.try_lock(lock.os_path_to_write()), wait_s=WAIT_S)
        if held is None:
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "CONTEXT_RUNNING",
                f"another call is writing {row.name}'s context package",
                f"Wait for it to end, then run it again: {again(row)}",
            )
        try:
            yield
        finally:
            locks.unlock(held)

    def write(self, row: ScopeRow, there: Place, files: Sequence[Copy]) -> None:
        """Write each file, the index last, and take away those of toft's that are no more."""
        try:
            for one in files:
                path = there.top.joinpath(*one.path.split("/"))
                path.parent.mkdir(parents=True, exist_ok=True)
                replaced(path, one.text)
            there.drop(there.own - {one.path for one in files})
        except OSError as exc:
            raise HandlerError(
                ErrorCategory.RESOURCE,
                "CONTEXT_NOT_WRITTEN",
                f"a file of {row.name}'s context package could not be written "
                f"({type(exc).__name__})",
                f"Close what has a file of {CONTEXT_FOLDER} open, see that the disk has room, and "
                f"run it again: {again(row)}",
            ) from exc

    def warnings(self, row: ScopeRow, there: Place, package: Package) -> Iterator[Issue]:
        hidden = [one.path for one in (*package.documents, package.tasks) if one and one.hidden]
        if hidden:
            for path in hidden:  # it is made of the title
                self.context.mark_secret(path)
            yield Issue(
                "CONTEXT_SECRETS_HIDDEN",
                f"what looks like a secret is hidden in {len(hidden)} of the copies: "
                f"{', '.join(hidden[:5])}{', ...' if len(hidden) > 5 else ''}",
                "Take it out of the text in toft too, and keep it in the vault: toft vault add",
                ErrorCategory.PERMISSION,
            )
        if package.cut:
            yield Issue(
                "CONTEXT_CUT",
                f"{package.cut} of what is linked to {row.name} is not copied: too many, too large "
                "or not to be read",
                f"{CONTEXT_FOLDER}/{INDEX} names each and why. A package takes {MOST_DOCUMENTS} "
                f"documents, {MOST_TASKS} open tasks and {MOST_BYTES // 1_000_000} MB: unlink what "
                f"the project does not need (toft artifacts related {row.name}).",
                ErrorCategory.RESOURCE,
            )
        if there.others:
            many = len(there.others)
            yield Issue(
                "CONTEXT_OTHER_FILES",
                f"{many} file{'s' if many > 1 else ''} in {CONTEXT_FOLDER} that toft did not write "
                "stayed as they were",
                "Move what you want to keep into the project itself: git keeps nothing of "
                f"{CONTEXT_FOLDER}.",
                ErrorCategory.CONFLICT,
            )


def again(row: ScopeRow) -> str:
    return f"toft storage context {row.name}"


# -- the folder --------------------------------------------------------------------------------


class Place:
    """The folder of a package as it is found: toft's `own` files in it, and what is `others`', by
    their paths there. CONTEXT_PLACE_TAKEN when a link or somebody's file is where a folder or the
    index goes, before anything is written."""

    def __init__(self, top: ScopedPath) -> None:
        self.top = top
        self.own: set[str] = set()
        self.others: set[str] = set()
        for folder in (top.parent, top):
            if folder.is_link() or (folder.lexists() and not folder.is_dir()):
                raise taken(folder)
        if not top.exists():
            return
        for one in top.iterdir():
            if one.name in (DESIGNS, DECISIONS, DOCUMENTS):
                if one.is_link() or not one.is_dir():
                    raise taken(one)
                for file in one.iterdir():
                    self._sort(file, f"{one.name}/{file.name}")
            else:
                self._sort(one, one.name)
        for name in (INDEX, TASKS):
            if name in self.others:
                raise taken(top / name)

    def _sort(self, one: ScopedPath, path: str) -> None:
        (self.own if is_own(one) else self.others).add(path)

    def drop(self, paths: set[str]) -> None:
        """Take these of toft's files away, and the folders that held nothing else."""
        for path in sorted(paths):
            self.top.joinpath(*path.split("/")).unlink(missing_ok=True, read_only_too=True)
        for name in (DESIGNS, DECISIONS, DOCUMENTS):
            folder = self.top / name
            if folder.is_dir() and not any(True for _ in folder.iterdir()):
                folder.rmdir()


def is_own(path: ScopedPath) -> bool:
    """Whether toft wrote the file, which its first line says, or began to write one there."""
    try:
        if path.is_link() or not path.is_file():
            return False
        with path.open("rb") as file:
            return file.read(len(CONTEXT_MARK)) == CONTEXT_MARK.encode()
    except (OSError, HandlerError):
        return False


def taken(path: ScopedPath) -> HandlerError:
    return HandlerError(
        ErrorCategory.CONFLICT,
        "CONTEXT_PLACE_TAKEN",
        f"{path.relative} is a link, or somebody else's file, so toft writes nothing there",
        f"Move it away, or delete it, and run this again: {CONTEXT_FOLDER} is toft's own folder "
        "of copies.",
    )


def replaced(path: ScopedPath, text: str) -> None:
    """Write a copy in the place of the one there, whole, and mark it read-only. Windows replaces no
    read-only file, so that one goes first."""
    path.unlink(missing_ok=True, read_only_too=True)
    path.write_text(text)
    os.chmod(path.os_path_to_write(), READ_ONLY)


# -- what goes into it ---------------------------------------------------------------------------


def gather(context: HandlerContext, row: ScopeRow, others: set[str]) -> Package:
    """What is linked to the project, read from docs and work; `others` are the paths that somebody
    else's files have."""
    links = context.dispatch("artifacts.linked", ids=[row.id]).report["links"]
    ends: dict[str, dict[str, Any]] = {}
    said: dict[str, list[str]] = {}
    mentioned = set()
    for link in links:
        if link["type"] == MENTIONS:
            mentioned.add(link["id"])
            continue
        ends.setdefault(link["id"], link)
        way = link["type"].replace("_", " ")
        said.setdefault(link["id"], []).append(
            f"{row.name} {way} it" if link["direction"] == "->" else f"it {way} {row.name}"
        )
    package = Package(mentions=len(mentioned - ends.keys()))
    has = {spec.name for spec in context.dispatcher.modules()}
    documents = [one for one in ends.values() if one["end_type"] == "document"]
    tasks = [one for one in ends.values() if one["end_type"] == "task"]
    head, names, size = context_head(row.name), Names(others), 0
    for at, one in enumerate(documents):
        found = Found(one, "; ".join(said[one["id"]]))
        why = found.away
        if why is None and "docs" not in has:
            why = "the docs plugin is not installed"
        if why is None and at >= MOST_DOCUMENTS:
            why = "too many documents are linked"
        copy = None
        if why is None:
            copy, why = document(context, found, head, names)
        if copy is not None and size + len(copy.text.encode()) > MOST_BYTES:
            copy, why = None, "the documents are too large together"
        if copy is None:
            leave_out(package, found, why or "")
            continue
        size += len(copy.text.encode())
        package.documents.append(copy)
    read_tasks(context, package, [Found(one, "") for one in tasks], head, "work" in has)
    for one in ends.values():
        if one["end_type"] not in ("document", "task", "-"):
            found = Found(one, "; ".join(said[one["id"]]))
            what = one["end_type"].replace("_", " ")
            name = f" `{one['name']}`" if one["name"] else f" `{one['id']}`"
            package.others.append(f"- {what}{name}: {found.how}")
    return package


@dataclass(frozen=True)
class Found:
    """The other end of a link of the project's, and how they are linked, in words."""

    end: dict[str, Any]
    how: str

    @property
    def id(self) -> str:
        return str(self.end["id"])

    @property
    def title(self) -> str:
        return own_part(str(self.end["name"]))

    @property
    def away(self) -> str | None:
        """Why it is not copied, when its artifact says so already; "" for one that is gone."""
        status = self.end["status"]
        return None if status == "active" else "" if status in ("missing", "trashed") else status


def leave_out(package: Package, found: Found, why: str) -> None:
    """Name what is not copied in the index; one that is gone or in the trash is not named."""
    if not why:
        return
    package.left_out.append(f"- {found.title}: {why}")
    if why != found.away:
        package.cut += 1


class Names:
    """The names files get: each a title in kebab case, and no name twice, nor one that somebody
    else's file has. A title with no letter or digit in it gives none: then it is the id."""

    def __init__(self, taken_: set[str]) -> None:
        self._taken = {path.casefold() for path in taken_}

    def of(self, folder: str, title: str, id_: str) -> str:
        name = kebab(title) or own_part(id_).lower()
        path, n = f"{folder}/{name}.md", 1
        while path in self._taken:
            n += 1
            path = f"{folder}/{name}-{n}.md"
        self._taken.add(path)
        return path


def document(
    context: HandlerContext, found: Found, head: str, names: Names
) -> tuple[Copy | None, str | None]:
    """The copy of a document, or why there is none."""
    result = context.dispatch("docs.show", doc=found.id, check=False)
    if not result.ok:
        return None, f"it can't be read ({result.errors[0].code})"
    said = result.report
    if said["status"] != "active":
        return None, "" if said["status"] == "trashed" else said["status"]
    title = own_part(said["title"])
    about = [said["kind"], *said["fields"].values()]
    if personal_part(found.id) is not None:
        about.append("personal")
    about.append("a draft, not saved as a version yet" if said["draft"]
                 else f"version {said['version']}")  # fmt: skip
    line = ", ".join(str(one).replace("_", " ") for one in about)
    whole = f"{head}\n\n# {title}\n\n> {line}. {found.how}.\n\n{said['text']}"
    text = redact(whole)
    path = names.of(FOLDERS.get(said["kind"], DOCUMENTS), title, found.id)
    return Copy(path, title, text, f"{line}. {found.how}", hidden=text != whole), None


# -- the tasks -------------------------------------------------------------------------------------


def read_tasks(
    context: HandlerContext, package: Package, tasks: Sequence[Found], head: str, has_work: bool
) -> None:
    """The open tasks that are linked to the project, each with its description and its open
    subtasks, in one file."""
    parts, why = [], None if has_work else "the work plugin is not installed"
    for found in tasks:
        if found.away is not None:
            continue
        if why is not None or len(parts) >= MOST_TASKS:
            leave_out(package, found, why or "too many open tasks are linked")
            continue
        result = context.dispatch("work.show", task=found.id, check=False)
        if not result.ok:
            leave_out(package, found, f"it can't be read ({result.errors[0].code})")
            continue
        if result.report["status"] not in CLOSED:
            parts.append(told(context, result.report))
    package.open_tasks = len(parts)
    if parts:
        whole = "\n\n".join((head, "# Open tasks", *parts)) + "\n"
        text = redact(whole)
        many = f"{len(parts)} open task{'s' if len(parts) > 1 else ''}"
        package.tasks = Copy(TASKS, "Open tasks", text, many, hidden=text != whole)


def told(context: HandlerContext, task: dict[str, Any]) -> str:
    """A task as `tasks.md` says it."""
    parts = [f"## {own_part(task['title'])}", f"> {about_task(task)}. Its id is {task['id']}."]
    if task["description"].strip():
        parts.append(task["description"].strip("\n"))
    for sub in task["subtasks"]:
        if sub["status"] in CLOSED:
            continue
        parts.append(f"### {own_part(sub['title'])}")
        result = context.dispatch("work.show", task=sub["id"], check=False)
        description = result.report["description"].strip("\n") if result.ok else ""
        parts += [f"> {about_task(sub)}. A part of the task above.", *filter(None, [description])]
    return "\n\n".join(parts)


def about_task(task: dict[str, Any]) -> str:
    about = [task["status"].replace("_", " ")]
    if task["due"]:
        about.append(f"due {task['due']}")
    if task.get("priority") not in (None, "normal"):
        about.append(f"{task['priority']} priority")
    if task.get("waiting_for"):
        about.append(f"waits for {task['waiting_for']}")
    return ", ".join(about)


# -- the index -------------------------------------------------------------------------------------


def index(row: ScopeRow, package: Package) -> str:
    """The first file to read: what there is, and what was left out."""
    at = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    parts = [
        context_head(row.name),
        f"# The context package of {row.name}",
        f"Written {at} by toft, from what is linked to this project there. These are copies: "
        f"change the original in toft, then refresh them with `{again(row)}`.",
    ]
    by_folder = Counter(one.path.split("/")[0] for one in package.documents)
    for folder in (DESIGNS, DECISIONS, DOCUMENTS):
        if by_folder[folder]:
            lines = [
                f"- [{_in_brackets(one.title)}]({one.path}): {one.line}"
                for one in package.documents
                if one.path.startswith(f"{folder}/")
            ]
            parts += [f"## {folder.capitalize()}", "\n".join(lines)]
    if package.tasks is not None:
        parts += ["## Open tasks", f"- [{package.tasks.line}]({TASKS}), with their descriptions"]
    if package.others:
        parts += ["## Also linked", "\n".join(package.others)]
    if package.left_out:
        parts += ["## Not copied", "\n".join(package.left_out)]
    if package.mentions:
        one = package.mentions == 1
        parts.append(
            f"{package.mentions} document{' only mentions' if one else 's only mention'} this "
            f"project: `toft artifacts related {row.name}` lists {'it' if one else 'them'}."
        )
    if not (package.documents or package.tasks or package.others):
        parts.append(
            "Nothing to copy is linked to this project yet: `toft artifacts link "
            f"{row.name} implements DESIGN` links it to its design."
        )
    return redact("\n\n".join(parts) + "\n")


def _in_brackets(title: str) -> str:
    return title.replace("[", "\\[").replace("]", "\\]")


HANDLERS = (Context,)
