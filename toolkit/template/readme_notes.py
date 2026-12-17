"""Kit-specific notes that seed the notes part of each kit's README.md.

gen_readmes.py uses these only when a README has no notes block yet. After that the block in
README.md is the place to edit: regenerating keeps it. Each entry is a list of bullet texts.
"""

from __future__ import annotations

# Notes for tools in toolkit/tools, by tool name.
NOTES: dict[str, list[str]] = {}

# Notes for utilities in toolkit/utils, same rules as NOTES.
UTIL_NOTES: dict[str, list[str]] = {}
