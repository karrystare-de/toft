"""What was typed in `docs.edit` and no document could take (another encoding, too many bytes, a
document deleted meanwhile): the file the editor saved, moved as it is into `unsaved/` of the
module's own scope. A call's temp folder goes with the call, or at the next session's sweep;
this one toft never empties."""

from __future__ import annotations

import os

from toft.core.errors import HandlerError
from toft.core.ids import new_id
from toft.core.scoped_paths import ScopedPath
from toft.dispatch.handler import HandlerContext

LIBRARY = "library"  # the module's own scope
UNSAVED = "unsaved"


class Unsaved:
    """The level's unsaved texts. Make it before anything is typed: then a level that has no
    place for them (SCOPE_EXISTS: a scope of the owner's has the name) is refused in time."""

    def __init__(self, context: HandlerContext) -> None:
        made = context.dispatch("storage.path", scope=LIBRARY, relative=UNSAVED, write=True)
        self._folder: ScopedPath = made.value
        self._shown: str = made.report["path"]
        self._folder.mkdir(parents=True, exist_ok=True)

    def take(self, file: ScopedPath, id_: str) -> str | None:
        """Move `file`, what was typed for document `id_`, here: where it is now, or None when
        it could be neither moved nor copied. Its name says the document's id, never its title."""
        name = f"{id_}-{new_id()}.md"
        to = self._folder / name
        try:
            to.replace_from(file.os_path_itself())
        except (HandlerError, OSError):  # a program still holds it open, say
            try:
                to.write_bytes(file.read_bytes())
            except (HandlerError, OSError):
                return None
        return f"{self._shown}{os.sep}{name}"


def unsaved_texts(context: HandlerContext) -> list[str]:
    """The files the level's own unsaved texts are in, for the doctor to show."""
    try:
        found = context.dispatch("storage.path", scope=LIBRARY, relative=UNSAVED)
        names = [entry.name for entry in found.value.iterdir()]
    except (HandlerError, FileNotFoundError) as exc:
        if isinstance(exc, HandlerError) and exc.code != "SCOPE_NOT_FOUND":
            raise
        return []  # none yet
    return [f"{found.report['path']}{os.sep}{name}" for name in names]
