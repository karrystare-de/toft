"""Classification: how sensitive data is, from `public` to `restricted`. A scope, a lake and a
profile carry one; the checks that refuse data stricter than its target come with the writes
that need them."""

from __future__ import annotations

from typing import Literal

Classification = Literal["public", "internal", "confidential", "restricted"]
