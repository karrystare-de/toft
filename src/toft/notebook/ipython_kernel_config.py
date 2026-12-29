"""What IPython reads as a kernel of main's Python starts: toft's install puts it in
`.venv/etc/ipython/` (pyproject.toml). A kernel that toft gave a file for its history
(`toft.core.jupyter.HISTORY_VARIABLE`) keeps there what is typed in its cells, any other where it
did before. The person's own profile is read after it, and what that says counts."""

import os

c = get_config()  # type: ignore[name-defined]  # noqa: F821  # IPython gives it
if history := os.environ.get("TOFT_IPYTHON_HISTORY"):
    c.HistoryManager.hist_file = history
