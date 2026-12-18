"""toft-quits: a plugin for the worker's tests that ends the process while it is imported,
with a message that must never be printed."""

from __future__ import annotations

import sys

sys.exit("pw=IMPORT-MARKER-5d1")
