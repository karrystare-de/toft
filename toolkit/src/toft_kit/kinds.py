"""What a kit is, and where each kind lives.

A tool probes a connection to one system; a utility does any other small job (a check, a
one-shot task or a test server). Tools live in ``toolkit/tools/`` and carry the shared block of
``template/kit_common.py``; utilities live in ``toolkit/utils/`` and carry
``template/kit_util.py``'s.

Plain Python only: ``template/changed_items.py`` loads this file before anything is installed.
"""

from __future__ import annotations

from enum import StrEnum


class Kind(StrEnum):
    TOOL = "tool"
    UTILITY = "utility"

    @property
    def folder(self) -> str:
        """The toolkit folder kits of this kind live in."""
        return "tools" if self is Kind.TOOL else "utils"

    @property
    def block(self) -> str:
        """The template file whose shared block a kit of this kind carries."""
        return "kit_common.py" if self is Kind.TOOL else "kit_util.py"

    @classmethod
    def of_folder(cls, folder: str) -> Kind:
        for kind in cls:
            if kind.folder == folder:
                return kind
        raise ValueError(f"no kind lives in {folder!r}")
