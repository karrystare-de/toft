"""What IPython reads as a kernel of main's Python starts: toft's install puts it in
`.venv/etc/ipython/` (pyproject.toml). A kernel that toft gave a file for its history
(`toft.core.jupyter.HISTORY_VARIABLE`) keeps there what is typed in its cells, any other where it
did before. The person's own profile is read after it, and what that says counts.

No kernel stops for want of the file: its folder is made when it is missing (in a level that was
just restored), and given a `Path`, IPython itself goes on without one that it can't open."""

import os

c = get_config()  # type: ignore[name-defined]  # noqa: F821  # IPython gives it
if history := os.environ.get("TOFT_IPYTHON_HISTORY"):
    from toft.core.paths import in_private_folder  # here: any other kernel starts without toft

    c.HistoryManager.hist_file = in_private_folder(history)
