"""Classification: how sensitive data is, from `public` to `restricted`. A scope, a lake and a
profile carry one; the checks that refuse data stricter than its target come with the writes
that need them."""

from __future__ import annotations

from typing import Literal, get_args

Classification = Literal["public", "internal", "confidential", "restricted"]
LEVELS: tuple[Classification, ...] = get_args(Classification)  # laxest first
