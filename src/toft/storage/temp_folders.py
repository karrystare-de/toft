"""The tenant's temp folder, `temp/`: what is in it, by name, and paths storage acts in, each
checked to lie where its name says (a link on the way that leads elsewhere is refused).

- `temp/scopes/<id>/`: the temp scopes, each named by its id in lower case;
- `temp/sessions/<session>.lock`: each session's lock (`temp_locks`);
- `temp/projects/<scope id>/`: what a project's runs keep (`projects.project_temp`),
  removed by the sweep once no project's row names it;
- `temp/inline/`: where earlier versions kept a call's files, removed by the sweep;
- `temp/envs/`: the runtimes' uv scratch (its TEMP) and `env_test` logs;
- `temp/backlog`: when the last sweep ran out of time, while it has more to remove."""

from __future__ import annotations

import contextlib
import errno
import os
import re
import sys
from collections.abc import Iterable
from pathlib import Path

from toft.core.errors import ErrorCategory, HandlerError
from toft.core.paths import TEMP, locate, make_private_folder
from toft.core.scoped_paths import ScopedPath
from toft.core.tenant import TenantContext, toft_home

SCOPES = "scopes"
SESSIONS = "sessions"
PROJECTS = "projects"
INLINE = "inline"
BACKLOG = "backlog"  # temp/backlog: when the last sweep ran out of time, if it did
ENVS = "envs"  # temp/envs: uv's scratch for runtimes, and env_test logs
SESSION = re.compile(r"^[0-9A-Za-z]{1,64}$")  # a session id is a name, never a path
NAME = re.compile(r"^[0-9a-z]{26}$")  # a temp scope is named by its id, in lower case


def check_session(session: str) -> str:
    """`session` when it is a session id; INVALID_PARAMS otherwise, never repeating it."""
    if not SESSION.fullmatch(session):
        raise HandlerError(
            ErrorCategory.INVALID_INPUT,
            "INVALID_PARAMS",
            "`session` must be a session id (letters and digits), not a path",
            "Pass the calling Dispatcher's session_id.",
        )
    return session


def checked(tenant: TenantContext, folder: Path, rest: str) -> Path:
    """`folder`, which must lie in the tenant's temp folder at `rest`, by that name: a link
    on the way (at `temp/` itself too) that leads elsewhere is PATH_OUTSIDE_SCOPE, and so is
    a way that can't be followed to its end now (a link being swapped in: EINVAL)."""
    try:
        where = locate(toft_home(), tenant.name, folder)
    except OSError:
        where = None
    if where is None or where.area != TEMP or where.rest.casefold() != rest.casefold():
        raise HandlerError(
            ErrorCategory.PERMISSION,
            "PATH_OUTSIDE_SCOPE",
            "the tenant's temp folder, or a folder in it, leads elsewhere through a link",
            "Remove the link (or junction) at the tenant's temp folder or in it, then run "
            "the command again.",
        )
    return folder


def folder(tenant: TenantContext, *names: str) -> ScopedPath | None:
    """`temp/<names>` as a path storage acts in, checked; None when it is not there."""
    path = tenant.temp.joinpath(*names)
    if not os.path.isdir(path):
        return None
    return ScopedPath(scope=TEMP, folder=checked(tenant, path, "/".join(names)), writable=True)


def made(tenant: TenantContext, *names: str) -> ScopedPath:
    """`temp/<names>`, made (0700) with the folders above it in `temp/` when they are missing
    (a user may have deleted the tenant's temp folder to free space): each made through the
    checked one above it, so nothing is made through a link that leads elsewhere."""
    with contextlib.suppress(FileExistsError):  # made meanwhile by another session
        if not os.path.isdir(tenant.temp):
            make_private_folder(tenant.temp)
    top = ScopedPath(scope=TEMP, folder=checked(tenant, tenant.temp, ""), writable=True)
    for depth in range(1, len(names) + 1):
        with contextlib.suppress(FileExistsError):
            top.joinpath(*names[:depth]).mkdir(exist_ok=True)
    path = tenant.temp.joinpath(*names)
    return ScopedPath(scope=TEMP, folder=checked(tenant, path, "/".join(names)), writable=True)


def tidy(tenant: TenantContext, *names: str) -> None:
    """Remove `temp/<names>/` once it is empty, as the last of what it holds goes: storage
    makes it for them (`made`), so a call's scratch leaves no folder behind. It stays when it
    still holds something, when another session took it already, or when the OS says it is in
    use (Windows, while a create makes a folder in it); every other failure is raised. The
    removal acts on the folder itself through the checked one above it, never through a link
    at its name: a link there is the doctor's to name (`TEMP_LINKED`), never removed here."""
    if link_on_the_way(tenant, *names) is not None:
        return
    above = folder(tenant, *names[:-1])
    if above is None:  # the tenant's temp folder is gone: nothing to tidy
        return
    try:
        above.joinpath(names[-1]).rmdir()
    except FileNotFoundError:
        return
    except PermissionError:
        if sys.platform != "win32":  # Windows says so of a folder in use; POSIX means it
            raise
    except OSError as exc:
        if exc.errno not in (errno.ENOTEMPTY, errno.EEXIST):  # POSIX says either when not empty
            raise


def link_on_the_way(tenant: TenantContext, *names: str) -> Path | None:
    """The first link (or junction) on the way to `temp/<names>`, `temp/` included: toft
    makes none there, so one leads elsewhere. None when there is none."""
    for depth in range(len(names) + 1):
        path = tenant.temp.joinpath(*names[:depth])
        if is_link(path):
            return path
    return None


def remove_link(link: Path) -> str:
    """The fix for a link on the way in `temp/`: remove the link itself, named where it is
    in TOFT_HOME, never what it leads to."""
    return (
        f"Remove the link (or junction) at {link} itself, never what it leads to: toft makes "
        "and deletes nothing through it. Then run toft again; its sweep removes what is left."
    )


def folder_of(tenant: TenantContext, name: str) -> Path | None:
    """Where temp scope `name`'s folder is; None for a name toft never gives one, which is
    never joined to a path."""
    return tenant.temp / SCOPES / name if NAME.fullmatch(name) else None


def unowned(listed: Iterable[str], rows: Iterable[str]) -> list[str]:
    """The names `listed` in `temp/scopes/` (or `temp/projects/`) that no row names: any
    name, a link's or a file's too. A row owns its folder by its name in any case (one folder
    on a file system that ignores case)."""
    owned = {name.casefold() for name in rows}
    return [name for name in listed if name.casefold() not in owned]


def is_link(path: Path) -> bool:
    return os.path.islink(path) or os.path.isjunction(path)


def shown(name: str) -> str:
    """A temp scope's name as a message shows it: quoted when toft never gives it."""
    return name if NAME.fullmatch(name) else repr(name)
