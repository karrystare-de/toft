"""The docs module's clock: when a version is kept, and how long a document was in the trash."""

from __future__ import annotations

from datetime import UTC, datetime


def now() -> datetime:
    """The time, in UTC (a seam: a test moves it, so call it as `clock.now()`)."""
    return datetime.now(UTC)
