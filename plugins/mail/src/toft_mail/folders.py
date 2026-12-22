"""A folder named as people name it: `Inbox`, `Inbox/Invoices/2026` (light).

The folders every mailbox has are found by their English names whatever the mailbox's language
calls them; every other by the name Outlook shows, in any case.
"""

from __future__ import annotations

from itertools import islice

from toft.dispatch.downloads import shown
from toft_mail import errors
from toft_mail.mailbox import Folder, Mailbox, WellKnown

INBOX = "Inbox"
MAX_DEPTH = 20  # Exchange lets no one name a deeper one in one go either
MAX_NAME = 255
MAX_FOLDERS = 5_000  # in one folder
WELL_KNOWN = {
    "inbox": WellKnown.INBOX,
    "sent items": WellKnown.SENT,
    "drafts": WellKnown.DRAFTS,
    "deleted items": WellKnown.DELETED,
    "junk email": WellKnown.JUNK,
}


def folder_parts(path: str) -> tuple[str, ...]:
    """The names in a folder's path; INVALID_PARAMS for a path no folder has."""
    parts = tuple(part.strip() for part in path.split("/"))
    if not all(parts) or len(parts) > MAX_DEPTH or any(len(p) > MAX_NAME for p in parts):
        raise errors.invalid(
            "`folder` is no folder's path",
            f"Give a name (--folder Inbox) or a path of at most {MAX_DEPTH} names (--folder "
            "Inbox/Invoices), with nothing before the first or after the last.",
        )
    return parts


def find_folder(box: Mailbox, profile: str, path: str) -> Folder:
    """The folder `path` names; FOLDER_NOT_FOUND says which part is not there, and what is."""
    parts = folder_parts(path)
    known = WELL_KNOWN.get(parts[0].casefold())
    at = None if known is None else box.well_known(known)
    done = 0 if at is None else 1
    while done < len(parts):
        there = "/".join(parts[:done])
        inside = _folders(box, profile, at, there)
        found = _longest(inside, parts[done:])
        if found is None:
            raise _not_found(box, profile, parts[done:], there, inside)
        at, taken = found
        done += taken
    assert at is not None
    return at


def _folders(box: Mailbox, profile: str, parent: Folder | None, there: str) -> list[Folder]:
    held = list(islice(box.folders(parent), MAX_FOLDERS + 1))
    if len(held) > MAX_FOLDERS:
        raise errors.too_many_folders(profile, there, MAX_FOLDERS)
    return held


def _longest(folders: list[Folder], parts: tuple[str, ...]) -> tuple[Folder, int] | None:
    """The folder the next of `parts` name, and how many it takes: a folder's own name may hold
    a `/`, and then takes two."""
    names = {f.name.strip().casefold(): f for f in reversed(folders)}
    for taken in range(len(parts), 0, -1):
        found = names.get("/".join(parts[:taken]).casefold())
        if found is not None:
            return found, taken
    return None


def _not_found(
    box: Mailbox, profile: str, parts: tuple[str, ...], there: str, held: list[Folder]
) -> Exception:
    names = [f.name for f in held]
    inside: list[str] = []
    if not there:  # Outlook shows a folder of the Inbox beside it, and people name it so
        inbox = _folders(box, profile, box.well_known(WellKnown.INBOX), INBOX)
        if _longest(inbox, parts) is not None:
            inside = [f"{INBOX}/{'/'.join(parts)}"]
    return errors.folder_not_found(profile, shown(parts[0]), there, names, inside)
