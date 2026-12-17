"""Which plugin owns a connector platform: the one whose `ModuleSpec.connector_configs` holds
it. The planner adds that plugin's engine feature for a profile (`<plugin>[<platform>]`), and
`platform_owners` is the one lookup that says which plugin it is."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from toft.core.errors import ErrorCategory, HandlerError, did_you_mean
from toft.dispatch.module import ModuleSpec


def platform_owners(modules: Sequence[ModuleSpec], platform: Any, profile: str) -> list[ModuleSpec]:
    """The modules whose connector configs hold `platform`, the platform of profile `profile`;
    PROFILE_PLATFORM_UNOWNED, naming the owned platforms (a close one first), when none does.
    A platform that is not text is named by its type only."""
    owned = sorted({p for spec in modules for p in spec.connector_configs})
    if isinstance(platform, str):
        owners = [spec for spec in modules if platform in spec.connector_configs]
        if owners:
            return owners
        found = f"platform {platform!r}, which no installed plugin provides"
        near = did_you_mean(platform, owned)
    else:
        found, near = f"a platform that is not text ({type(platform).__name__})", ""
    hint = (
        f"{near} Install the plugin that provides this platform, or fix the profile's platform "
        f"(toft vault edit {profile})." + (f" Platforms here: {', '.join(owned)}." if owned else "")
    ).lstrip()
    raise HandlerError(
        ErrorCategory.INVALID_INPUT,
        "PROFILE_PLATFORM_UNOWNED",
        f"profile {profile!r} has {found}",
        hint,
    )
