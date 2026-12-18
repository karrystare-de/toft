"""toft-stops: a plugin for the worker's tests that raises KeyboardInterrupt while it is
imported, with a message that must never be printed."""

from __future__ import annotations

raise KeyboardInterrupt("pw=IMPORT-MARKER-5d1")
