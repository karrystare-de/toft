"""A project's source: the text of the files its last commit holds, and a new project made of
such texts. Promote takes a project to personal with them, so it takes no git history, no link
and nothing that could not be looked through.

It is read out of git's own objects, never from the folder: what is not committed yet, and what
git ignores, is no source. What stays behind is named with why: the project's `inputs/` and
`outputs/`, which are data; a file of settings and secrets (`.env`); what is no UTF-8 text; a link,
a submodule, a pointer Git LFS left; a name that not every machine can hold."""

from __future__ import annotations

import re
import subprocess
from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.names import name_problem, same_name_key
from toft.core.scoped_paths import relative_parts
from toft.dispatch import Outcome, Request
from toft.storage import env_files, scopes
from toft.storage.projects import (
    GIT_READS,
    GIT_SAFE,
    GIT_TIMEOUT,
    ProjectHandler,
    ScopeParams,
    git_command,
    git_output,
    git_variables,
    refuse_config_commands,
)
from toft.storage.template import ENV_FILE

FILE_MAX = 5_000_000  # bytes of one file; one that a person wrote has far fewer
TOTAL_MAX = 20_000_000
FILES_MAX = 5_000
DATA = ("inputs", "outputs")  # the folders of a project that hold data
KEEP = ".gitkeep"  # what keeps an empty folder in git, and is no data
GIT_FOLDER = ".git"

_ENTRY = re.compile(r"(?P<mode>\d+) (?P<type>\w+) (?P<oid>[0-9a-f]+) +(?P<size>\d+|-|BAD)\t")
_LFS = "version https://git-lfs.github.com/spec/"


PROGRAM = "100755"  # the mode of a file git marks as executable


@dataclass(frozen=True)
class Entry:
    """A file of a commit, as `git ls-tree` lists it."""

    path: str
    mode: str
    type: str
    oid: str
    size: int

    def left_out(self) -> str | None:
        """Why it stays behind, as far as its name and kind say; None when it is read."""
        top, _, rest = self.path.partition("/")
        name = self.path.rpartition("/")[2]
        if self.type == "commit":
            return "another repository (a submodule)"
        if self.mode == "120000":
            return "a link"
        if rest and top in DATA and name != KEEP:
            return f"data: the project's {top}/ stays"
        if ENV_FILE.fullmatch(name):
            return "it holds this machine's settings and secrets"
        why = next(filter(None, map(name_problem, self.path.split("/"))), None)
        if why is not None:
            return f"a name in its path {why}"
        return "too large to look through" if self.size > FILE_MAX else None


class ReadSource(ProjectHandler):
    """Give the text of the files a project's last commit holds, for a module that copies it."""

    name = "storage.source"
    params_cls = ScopeParams
    safety_tier = "S0"
    hidden = True
    child_only = True
    history_keys = ("scope", "files", "uncommitted")

    def on_handle(self, request: Request) -> Outcome:
        p: ScopeParams = request.params
        row = self.project(p.scope)
        git = git_command()
        root = scopes.checked_folder(self.tenant, row.name)
        if not root.is_dir():
            raise scopes.folder_missing(row.name)
        env = git_variables(self.tenant, row, root)
        # it reads objects and enters no submodule, so what those name can't run
        refuse_config_commands(git, root, env, row.name, submodules=False)
        commit = (git_output(git, root, env, "rev-parse", "--verify", "-q", "HEAD") or "").strip()
        if not commit:
            found, _ = env_files.asked(self.tenant, row)
            raise HandlerError(
                ErrorCategory.CONFLICT,
                "NO_COMMIT",
                "the project has no commit, and only what is committed is its source",
                f"{env_files.before_adding(row, found)}Add the files that belong to it, by name: "
                f"toft storage git {row.name} add FILE , then commit them: toft storage git "
                f'{row.name} -- commit -m "..."',
            )
        entries = list(_entries(git, root, env, commit))
        texts, left = _sorted_out(git, root, env, entries, row.name)
        status = ("status", "--porcelain", "-z", "--no-renames", "--ignore-submodules=all")
        changed = git_output(git, root, env, "--no-optional-locks", *status)
        report = {
            "scope": row.name,
            "commit": commit,
            "files": len(texts),
            "uncommitted": len([line for line in (changed or "").split("\0") if line]),
            "left_out": [{"path": path, "why": why} for path, why in left.items()],
            "executable": sorted(e.path for e in entries if e.mode == PROGRAM and e.path in texts),
        }
        return Outcome(report=report, value=texts)


def _sorted_out(
    git: str, root: Path, env: Mapping[str, str], entries: list[Entry], scope: str
) -> tuple[dict[str, str], dict[str, str]]:
    """The texts by path, and why each other file stays behind."""
    left: dict[str, str] = {}
    wanted: list[Entry] = []
    taken: dict[str, str] = {}
    for entry in entries:
        why = entry.left_out()
        if why is None:
            first = taken.setdefault(same_name_key(entry.path), entry.path)
            if first != entry.path:
                why = f"its name differs from {first}'s only in case"
        if why is None:
            wanted.append(entry)
        else:
            left[entry.path] = why
    if len(wanted) > FILES_MAX or sum(entry.size for entry in wanted) > TOTAL_MAX:
        raise HandlerError(
            ErrorCategory.RESOURCE,
            "SOURCE_TOO_LARGE",
            f"the project has {len(wanted)} files of source with "
            f"{sum(entry.size for entry in wanted)} bytes, more than can be looked through: "
            f"{FILES_MAX} files with {TOTAL_MAX} bytes at most",
            f"Take what is no source out of git: toft storage git {scope} -- rm --cached PATH, "
            "then commit.",
        )
    texts: dict[str, str] = {}
    for entry, data in zip(wanted, _blobs(git, root, env, wanted), strict=True):
        text = _text(data)
        if text is None:
            kind = "text" if b"\0" in data else "UTF-8 text"
            left[entry.path] = f"no {kind}, so nothing can look through it"
        elif text.startswith(_LFS):
            left[entry.path] = "kept by Git LFS: only a pointer to it is here"
        else:
            texts[entry.path] = text
    return texts, dict(sorted(left.items()))


def _text(data: bytes) -> str | None:
    if b"\0" in data:  # UTF-16 too: no editor of today writes source in it
        return None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        return None


def _entries(git: str, root: Path, env: Mapping[str, str], commit: str) -> Iterator[Entry]:
    listed = _run(git, root, env, ("ls-tree", "-r", "-z", "-l", "--full-tree", commit))
    for line in listed.split(b"\0"):
        said = line.decode("utf-8", "replace")  # a name that is no UTF-8 is refused for its `�`
        found = _ENTRY.match(said)
        if found is None:
            continue
        size = int(found["size"]) if found["size"].isdecimal() else 0
        yield Entry(said[found.end() :], found["mode"], found["type"], found["oid"], size)


def _blobs(git: str, root: Path, env: Mapping[str, str], entries: list[Entry]) -> Iterator[bytes]:
    """Each file's bytes, as the commit holds them: no filter of git's changes them."""
    if not entries:
        return
    asked = "".join(f"{entry.oid}\n" for entry in entries).encode()
    out = _run(git, root, env, ("cat-file", "--batch"), asked)
    at = 0
    for _ in entries:
        end = out.index(b"\n", at)
        head = out[at:end].split()  # `<oid> blob <size>`, or `<oid> missing`
        if len(head) != 3:
            raise _git_failed()
        size = int(head[2])
        yield out[end + 1 : end + 1 + size]
        at = end + 1 + size + 1


def _run(
    git: str, root: Path, env: Mapping[str, str], args: tuple[str, ...], given: bytes = b""
) -> bytes:
    """A git command's stdout, as bytes; GIT_FAILED when it fails."""
    try:
        done = subprocess.run(
            [git, "-C", str(root), *GIT_SAFE, *args],
            env={**env, **GIT_READS},
            input=given,
            capture_output=True,
            timeout=GIT_TIMEOUT,
            check=False,
        )
    except (OSError, subprocess.TimeoutExpired):
        raise _git_failed() from None
    if done.returncode != 0:
        raise _git_failed()
    return done.stdout


def _git_failed() -> HandlerError:
    return HandlerError(
        ErrorCategory.EXTERNAL,
        "GIT_FAILED",
        "git could not read the project's last commit",
        "Look at the repository: toft storage git SCOPE -- fsck",
    )


def checked_source(value: Any) -> dict[str, str]:
    """The files a new project is made of, by path: INVALID_PARAMS for anything else than
    texts, each at a path of its own that every machine can hold, none in `.git`."""
    if not isinstance(value, Mapping) or not value:
        raise _not_files("a project is made of its files: a mapping of each path to its text")
    files: dict[str, str] = {}
    keys: set[str] = set()
    for path, text in value.items():
        if not isinstance(path, str) or not isinstance(text, str):
            raise _not_files("a project's file is no text at a path")
        parts = relative_parts(path)
        if any(part.casefold() == GIT_FOLDER for part in parts):
            raise _not_files("a project's file lies in a `.git` folder")
        try:
            text.encode("utf-8")
        except UnicodeEncodeError:
            raise _not_files("a project's file holds half a character") from None
        name = "/".join(parts)
        if same_name_key(name) in keys:
            raise _not_files("two of a project's files have one path")
        keys.add(same_name_key(name))
        files[name] = text
    if any(same_name_key(folder) in keys for name in files for folder in _folders(name)):
        raise _not_files("a project's file is where a folder is needed")
    return files


def _folders(path: str) -> Iterator[str]:
    while path := path.rpartition("/")[0]:
        yield path


def _not_files(message: str) -> HandlerError:
    return HandlerError(
        ErrorCategory.INVALID_INPUT,
        "INVALID_PARAMS",
        message,
        "Give value={path: text}, each path inside the project, e.g. src/fx/__init__.py; "
        "without a value, the project gets toft's template.",
    )


HANDLERS = (ReadSource,)
