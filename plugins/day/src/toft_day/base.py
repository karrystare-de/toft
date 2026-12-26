"""What the operations share that keep something of the day."""

from __future__ import annotations

from datetime import datetime
from typing import cast

from toft.core.tenant import TenantContext
from toft.dispatch import Handler
from toft_day.catalog import DayCatalog, Window


class DayHandler(Handler):
    module = "day"
    safety_tier = "S1"

    @property
    def tenant(self) -> TenantContext:
        return cast(TenantContext, self.context.tenant)  # every operation here needs one

    def window(self, now: datetime) -> Window:
        with DayCatalog.for_tenant(self.tenant) as catalog:
            return catalog.window(now)
