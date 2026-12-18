"""toft-broken: a plugin for the worker's tests that is there, but fails to import (it needs
a package the runtime does not have)."""

from __future__ import annotations

import toft_package_this_runtime_lacks  # noqa: F401
