"""The built front end: every file of `web/`, read once at the start and answered from memory
by its exact path, so no request names a file on disk."""

from __future__ import annotations

import hashlib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

from toft.core.errors import ErrorCategory, HandlerError

WEB = Path(__file__).parent / "web"
INDEX = "/index.html"
TYPES = {
    ".html": "text/html",
    ".js": "text/javascript",
    ".css": "text/css",
    ".svg": "image/svg+xml",
    ".woff2": "font/woff2",
}
AS_THE_COMPUTER = "light dark"  # a page that has both, of which the browser takes the computer's
# each look as Personal keeps it, and as a page has it (CSS `color-scheme`); '' is the default
LOOKS: Mapping[str, str] = {"": AS_THE_COMPUTER, "light": "light", "dark": "dark"}


@dataclass(frozen=True)
class Pages:
    """Each file by its path in the address, with its type."""

    files: Mapping[str, tuple[bytes, str]]

    @classmethod
    def read(cls, folder: Path = WEB) -> Pages:
        """The files of `folder` with a type of `TYPES`; NOT_BUILT without a page."""
        files = {
            f"/{path.relative_to(folder).as_posix()}": (path.read_bytes(), TYPES[path.suffix])
            for path in sorted(folder.rglob("*"))
            if path.suffix in TYPES and path.is_file()
        }
        if INDEX not in files:
            raise HandlerError(
                ErrorCategory.NOT_FOUND,
                "CONSOLE_NOT_BUILT",
                "this checkout holds no built console",
                "Get the built files back: git checkout -- src/toft/console/web. After a change "
                "to console/, build them: npm ci --ignore-scripts, then npm run build, there.",
            )
        return cls(files)

    @property
    def index(self) -> tuple[bytes, str]:
        return self.files[INDEX]

    def page_in(self, look: str) -> tuple[bytes, str]:
        """The page in a look of `LOOKS`. It names its own in one place, its `color-scheme`, which
        is as the computer has it as it is built (`console/index.html`)."""
        page, kind = self.index
        its, now = (f'content="{one}"'.encode() for one in (AS_THE_COMPUTER, LOOKS[look]))
        return page.replace(its, now), kind

    @cached_property
    def built(self) -> str:
        """Which page this is: another one after any change of it, as the names of the built files
        go by what they hold and the page has them."""
        return hashlib.sha256(self.index[0]).hexdigest()[:16]
