"""The contents manager a tenant's JupyterLab serves its files with: JupyterLab's own, which
refuses every path whose real path leaves the server's root, the tenant's notebooks folder
(the design: its file browser shows "only that folder"). A link or junction in the folder
that leads out of it is outside: reading, saving, renaming, copying, deleting and
checkpoints through it are refused (403), and a folder's listing leaves it out. Without
this, a junction to another tenant's folder would let one tenant's JupyterLab read and write
the other's notebooks."""

from __future__ import annotations

from contextvars import ContextVar
from typing import Any

from jupyter_server.services.contents.filecheckpoints import AsyncFileCheckpoints
from jupyter_server.services.contents.largefilemanager import AsyncLargeFileManager
from tornado.web import HTTPError
from traitlets import default

from toft.core import jupyter

# set while a folder is listed: its entries that lead out are left out, not refused
_LISTING: ContextVar[bool] = ContextVar("listing", default=False)


class _InsideRoot:
    """Refuse any API path whose real path, links and junctions followed, leaves the root."""

    root_dir: str

    def _get_os_path(self, path: str) -> str:
        os_path: str = super()._get_os_path(path)  # type: ignore[misc]
        if not jupyter.within_root(os_path, self.root_dir):
            raise HTTPError(403, f"{path} leads out of the notebooks folder")
        return os_path


class InsideCheckpoints(_InsideRoot, AsyncFileCheckpoints):
    """Checkpoints kept beside notebooks inside the root only."""


class InsideContentsManager(_InsideRoot, AsyncLargeFileManager):
    """JupyterLab's contents manager, kept inside the root."""

    @default("checkpoints_class")
    def _checkpoints_class_default(self) -> type:
        return InsideCheckpoints

    def _inside(self, path: str) -> bool:
        where = AsyncLargeFileManager._get_os_path(self, path)  # unchecked: checked here
        return jupyter.within_root(where, self.root_dir)

    async def get(self, path: str, **kwargs: Any) -> dict[str, Any] | None:  # type: ignore[override]
        if _LISTING.get() and not self._inside(path):
            return None  # an entry of a listing that leads out: left out
        return await super().get(path, **kwargs)

    async def _dir_model(self, path: str, content: bool = True) -> dict[str, Any]:
        listing = _LISTING.set(True)
        try:
            model: dict[str, Any] = await super()._dir_model(path, content=content)
        finally:
            _LISTING.reset(listing)
        if model.get("content"):
            model["content"] = [entry for entry in model["content"] if entry is not None]
        return model
