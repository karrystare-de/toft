"""toft-noisy: a plugin for the worker's `--doctor` test that prints while it is imported,
to stdout and to file descriptor 1, then fails to import."""

from __future__ import annotations

import os

print("noisy import", flush=True)
os.write(1, b"noisy fd 1\n")
raise ImportError("toft-noisy fails to import on purpose")
