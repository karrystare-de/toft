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

**What is personal's stays out of a tenant's project** unless the owner picked it for this one
(`Choice`): a document or a task that is linked to the project, or to a design it implements. The
folder says of the others only how many there are, no title. What is picked is kept with the project
in storage's catalog, so a refresh brings the same ones, and never one that was linked since. A
copy of one says that it is personal's.

**toft never reads them back.** Asked again it writes every file anew and takes away those of what
is linked no more. It knows its own files by their first line (`template.context_head`), and leaves
any other file alone. Each file is marked read-only, so that an editor says so before somebody
types into a copy. It is no lock: the owner, and an agent, may take the mark off."""

from __future__ import annotations

import os
import re
import stat
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from toft.contracts import Issue
from toft.core import locks
from toft.core.errors import ErrorCategory, HandlerError
from toft.core.mentions import readings
from toft.core.names import kebab
from toft.core.personal import (
    COPIED,
    PREFIX,
    from_tenant,
    linked_personal,
    own_part,
    personal_part,
    picked,
)
from toft.core.redact import redact
from toft.core.scoped_paths import ScopedPath
from toft.core.shell import quoted
from toft.dispatch import HandlerContext, Outcome, Request
from toft.storage import scopes, temp_folders
from toft.storage.catalog import ScopeRow, StorageCatalog, read_catalog
from toft.storage.projects import (
    ProjectHandler,
    ScopeParams,
    find_git,
    git_output,
    git_variables,
)
from toft.storage.template import CONTEXT_FOLDER, CONTEXT_MARK, context_head

INDEX, TASKS = "README.md", "tasks.md"
DESIGNS, DECISIONS, DOCUMENTS = "designs", "decisions", "documents"
FOLDERS = {"design": DESIGNS, "decision": DECISIONS}  # by the document's kind; any other: DOCUMENTS
MOST_DOCUMENTS, MOST_TASKS = 200, 500  # an agent reads no more, and nobody links more by hand
MOST_BYTES = 20_000_000  # of all the documents together
WAIT_S = 10.0  # for another call that writes the same project's
LOCK = "context.lock"
MENTIONS, IMPLEMENTS = "mentions", "implements"
GONE = ("missing", "trashed")
UNKNOWN = "-"  # the type of an artifact that is gone, or of one of personal's that can't be read
CLOSED = ("done", "dropped")
SHOWN = 5  # titles that a warning names
PICK = {"id": str, "type": str, "title": str, "name": str}
PERSONAL_CHOICE = "context_personal"  # what the shell completes: `Choices`
FROM_PERSONAL = "Copied from the owner's personal level, as they picked it for this project"
READ_ONLY = stat.S_IREAD | stat.S_IRGRP | stat.S_IROTH


# a link to one of personal's in a tenant's text, up to what its name may hold
_TO_PERSONAL = re.compile(r"!?\[\[\s*personal:((?:[^\[\]\r\n]|\\[\[\]])*)\]\]")
NOT_COPIED = "[one of personal's, not copied]"


@dataclass(frozen=True, kw_only=True)
class ContextParams(ScopeParams):
    bring: list[str] = field(
        default_factory=list,
        metadata={
            "help": "A document or a task of personal's to copy too, by its title: one linked to "
            "the project, or to a design it implements. It is brought again at each refresh "
            "(default: those brought before).",
            "complete": PERSONAL_CHOICE,
            "unrecorded": True,
        },
    )
    take_out: list[str] = field(
        default_factory=list,
        metadata={
            "help": "One of personal's that was brought before, to take out again with its copy.",
            "complete": PERSONAL_CHOICE,
            "unrecorded": True,
        },
    )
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


@dataclass(frozen=True)
class Choice:
    """What of personal's a tenant's project may have a copy of (`linked`, each as `linked_personal`
    says it), and which of them the owner picked, by their ids."""

    linked: Sequence[dict[str, str]] = ()
    ids: frozenset[str] = frozenset()
    in_tenant: bool = True

    def of(self, *, picked: bool) -> list[dict[str, str]]:
        return [one for one in self.linked if (one["id"] in self.ids) is picked]

    def without_others(self, text: str) -> str:
        """A tenant's text without the titles of personal's that its links to them hold, but those
        that are picked. At personal itself they are its own."""
        if not self.in_tenant:
            return text
        titles = {one["title"].casefold() for one in self.of(picked=True)}

        def shown(link: re.Match[str]) -> str:
            its = {one.name.casefold() for one in readings(PREFIX + link[1])}
            return link[0] if its & titles else NOT_COPIED

        return _TO_PERSONAL.sub(shown, text)


@dataclass
class Package:
    """What a project's package holds, before anything is written."""

    choice: Choice = field(default_factory=Choice)
    personal: int = 0  # how many of personal's are linked and not copied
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
    toft never reads them back, so an edit there is lost.

    In a tenant, what is personal's is left out, and said, unless you --bring it; it stays picked
    until you --take-out it."""

    name = "storage.context"
    params_cls = ContextParams
    history_keys = ("name", "documents", "tasks", "removed", "dry_run")
    tables = {"files": {"path": str, "title": str}, "personal": PICK, "personal_left_out": PICK}

    def on_handle(self, request: Request[ContextParams]) -> Outcome:
        p = request.params
        row = self.project(p.scope)
        with self.alone(row):
            top = scopes.scoped(self.tenant, row, CONTEXT_FOLDER, writable=True)
            there = Place(top)
            links = linked_to(self.context, row, from_tenant(self.tenant))
            choice = self.chosen(row, links, p)
            package = gather(self.context, row, there.others, links, choice)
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
                "personal": choice.of(picked=True),
                "personal_left_out": choice.of(picked=False),
                "dry_run": p.dry_run,
            }
            if not p.dry_run:
                with StorageCatalog.for_tenant(self.tenant) as cat, cat.transaction():
                    cat.pick(row.id, choice.ids)  # first: a write that fails is done again
                self.write(row, there, files)
        return Outcome(report=report, warnings=tuple(self.warnings(row, there, package)))

    def chosen(self, row: ScopeRow, links: Links, p: ContextParams) -> Choice:
        """What was picked before and is linked still, with what this call brings and without what
        it takes out."""
        among = linked_personal(links.every)
        for one in among:
            self.context.mark_secret(one["title"])
        with read_catalog(self.tenant) as cat:
            before = set() if cat is None else cat.picked(row.id)
        # one that is put away, or can't be read just now, stays picked while it is linked
        before &= {one["id"] for one in links.every if one["type"] != MENTIONS}
        bring = picked(p.bring, among, row.name)
        out = picked(p.take_out, [one for one in among if one["id"] in {*before, *bring}], row.name)
        return Choice(among, frozenset({*before, *bring} - {*out}), from_tenant(self.tenant))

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
        if left := package.choice.of(picked=False):
            names = ", ".join(f"“{one['title']}”" for one in left[:SHOWN])
            more = f" and {len(left) - SHOWN} more" if len(left) > SHOWN else ""
            its = "document or task" if len(left) == 1 else "documents and tasks"
            yield Issue(
                "CONTEXT_PERSONAL_LEFT_OUT",
                f"{len(left)} {its} of personal's linked to {row.name} "
                f"{'is' if len(left) == 1 else 'are'} not copied into its folder: {names}{more}",
                f"Copy one there if you want it: {again(row)} --bring {quoted(left[0]['name'])}",
                ErrorCategory.PERMISSION,
            )
        if self.is_kept_by_git(row):
            yield Issue(
                "CONTEXT_NOT_IGNORED",
                f"git does not ignore {CONTEXT_FOLDER} in {row.name}, so a commit would take the "
                "copies with it",
                f"Add this line to the project's .gitignore: {CONTEXT_FOLDER.split('/')[0]}/ "
                f"(toft does not change that file). What git has of it already goes with: toft "
                f"storage git {row.name} -- rm -r --cached {CONTEXT_FOLDER}",
                ErrorCategory.CONFLICT,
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

    def is_kept_by_git(self, row: ScopeRow) -> bool:
        """Whether git would commit the package, or has: it lists a file of the folder that it
        follows, or that nothing tells it to ignore."""
        root, git = scopes.checked_folder(self.tenant, row.name), find_git()
        if git is None or not (root / ".git").exists():
            return False
        listed = ("ls-files", "--cached", "--others", "--exclude-standard", "--", CONTEXT_FOLDER)
        return bool(git_output(git, root, git_variables(self.tenant, row, root), *listed))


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


@dataclass(frozen=True)
class Links:
    """The lines of `artifacts.linked`: those of the project, and of the designs it implements
    those that lead to something of personal's, by the design."""

    own: Sequence[dict[str, Any]]
    of_designs: Mapping[str, Sequence[dict[str, Any]]] = field(default_factory=dict)

    @property
    def every(self) -> list[dict[str, Any]]:
        return [*self.own, *(line for lines in self.of_designs.values() for line in lines)]


def linked_to(context: HandlerContext, row: ScopeRow, in_tenant: bool) -> Links:
    own = context.dispatch("artifacts.linked", ids=[row.id]).report["links"]
    designs = {
        one["id"]: str(one["name"])
        for one in own
        if (one["type"], one["direction"], one["end_type"]) == (IMPLEMENTS, "->", "document")
        and one["status"] == "active" and personal_part(one["id"]) is None
    }  # fmt: skip
    if not (in_tenant and designs):
        return Links(own)
    of_designs: dict[str, list[dict[str, Any]]] = {}
    for line in context.dispatch("artifacts.linked", ids=list(designs)).report["links"]:
        if personal_part(line["id"]) is not None and line["end_type"] in (*COPIED, UNKNOWN):
            of_designs.setdefault(designs[line["of"]], []).append(line)
    return Links(own, of_designs)


def gather(
    context: HandlerContext, row: ScopeRow, others: set[str], links: Links, choice: Choice
) -> Package:
    """What is linked to the project, read from docs and work; `others` are the paths that somebody
    else's files have."""
    ends: dict[str, dict[str, Any]] = {}
    said: dict[str, list[str]] = {}
    mentioned, personal = set(), set()
    for of, lines in ((row.name, links.own), *links.of_designs.items()):
        for link in lines:
            if link["type"] == MENTIONS:
                mentioned |= {link["id"]} if of == row.name else set()
                continue
            if personal_part(link["id"]) is not None and link["id"] not in choice.ids:
                personal |= {link["id"]} if link["status"] not in GONE else set()
                continue
            ends.setdefault(link["id"], link)
            way = link["type"].replace("_", " ")
            by = of if of == row.name else f"the design “{of}”"
            said.setdefault(link["id"], []).append(
                f"{by} {way} it" if link["direction"] == "->" else f"it {way} {by}"
            )
    package = Package(choice, len(personal), mentions=len(mentioned - ends.keys() - personal))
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
            copy, why = document(context, found, head, names, choice)
        if copy is not None and size + len(copy.text.encode()) > MOST_BYTES:
            copy, why = None, "the documents are too large together"
        if copy is None:
            leave_out(package, found, why or "")
            continue
        size += len(copy.text.encode())
        package.documents.append(copy)
    read_tasks(context, package, [Found(one, "") for one in tasks], head, "work" in has)
    for one in ends.values():
        if one["end_type"] == UNKNOWN and one["status"] not in GONE:
            leave_out(package, Found(one, ""), "personal's catalog can't be read now")
        if one["end_type"] not in (*COPIED, UNKNOWN):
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
        return None if status == "active" else "" if status in GONE else status


def leave_out(package: Package, found: Found, why: str) -> None:
    """Name what is not copied in the index; one that is gone or in the trash is not named."""
    if not why:
        return
    package.left_out.append(f"- {found.title or found.id}: {why}")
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
    context: HandlerContext, found: Found, head: str, names: Names, choice: Choice
) -> tuple[Copy | None, str | None]:
    """The copy of a document, or why there is none."""
    result = context.dispatch("docs.show", doc=found.id, check=False)
    if not result.ok:
        return None, f"it can't be read ({result.errors[0].code})"
    said = result.report
    if said["status"] != "active":
        return None, "" if said["status"] == "trashed" else said["status"]
    title = own_part(said["title"])
    about, text, mark = [said["kind"], *said["fields"].values()], said["text"], ""
    if found.id in choice.ids:
        about.append("personal")
        mark = f"> **Personal.** {FROM_PERSONAL}.\n>\n"
    else:
        text = choice.without_others(text)
    about.append("a draft, not saved as a version yet" if said["draft"]
                 else f"version {said['version']}")  # fmt: skip
    line = ", ".join(str(one).replace("_", " ") for one in about)
    whole = f"{head}\n\n# {title}\n\n{mark}> {line}. {found.how}.\n\n{text}"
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
            picked = found.id in package.choice.ids
            text = told(context, result.report, picked=picked)
            parts.append(text if picked else package.choice.without_others(text))
    package.open_tasks = len(parts)
    if parts:
        whole = "\n\n".join((head, "# Open tasks", *parts)) + "\n"
        text = redact(whole)
        many = f"{len(parts)} open task{'s' if len(parts) > 1 else ''}"
        package.tasks = Copy(TASKS, "Open tasks", text, many, hidden=text != whole)


def told(context: HandlerContext, task: dict[str, Any], *, picked: bool) -> str:
    """A task as `tasks.md` says it; `picked`: one of personal's."""
    mark = f"> **Personal.** {FROM_PERSONAL}.\n>\n" if picked else ""
    parts = [
        f"## {own_part(task['title'])}",
        f"{mark}> {about_task(task)}. Its id is {task['id']}.",
    ]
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
    if package.personal:
        parts.append(
            f"{package.personal} more of what is linked is the owner's own, from their personal "
            "level, and is not copied here."
        )
    if package.mentions:
        one = package.mentions == 1
        parts.append(
            f"{package.mentions} document{' only mentions' if one else 's only mention'} this "
            f"project: `toft artifacts related {row.name}` lists {'it' if one else 'them'}."
        )
    if not (package.documents or package.tasks or package.others or package.personal):
        parts.append(
            "Nothing to copy is linked to this project yet: `toft artifacts link "
            f"{row.name} implements DESIGN` links it to its design."
        )
    return redact("\n\n".join(parts) + "\n")


def _in_brackets(title: str) -> str:
    return title.replace("[", "\\[").replace("]", "\\]")


# -- what of personal's can be picked --------------------------------------------------------------


class Choices(ProjectHandler):
    """What of personal's a project's context package can have a copy of, and has."""

    name = "storage.context_choices"
    params_cls = ScopeParams
    safety_tier = "S0"
    reads_only = True
    recorded = False
    hidden = True
    tables = {"personal": PICK | {"picked": bool}}

    def on_handle(self, request: Request[ScopeParams]) -> Outcome:
        row = self.project(request.params.scope)
        among = linked_personal(linked_to(self.context, row, from_tenant(self.tenant)).every)
        with read_catalog(self.tenant) as cat:
            ids = set() if cat is None else cat.picked(row.id)
        listed = [one | {"picked": one["id"] in ids} for one in among]
        return Outcome(report={"name": row.name, "personal": listed})


HANDLERS = (Context, Choices)
